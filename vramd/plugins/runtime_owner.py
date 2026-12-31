"""Persistent local Runtime Owner lifecycle and authenticated request endpoint.

The owner acquires the per-installation kernel lock before constructing the
canonical Toolbox application. It publishes one authenticated local endpoint
and keeps the application alive until an explicit shutdown request or host
shutdown. API and CLI attachment are separate clients built in later slices.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Mapping

from .runtime_owner_identity import (
    RuntimeOwnerIdentityError,
    RuntimeOwnerPaths,
    build_owner_identity,
    create_owner_capability,
    read_owner_capability,
    write_owner_identity,
)
from .runtime_owner_lock import (
    RuntimeOwnerAlreadyRunning,
    RuntimeOwnerLock,
    RuntimeOwnerLockError,
    acquire_runtime_owner_lock,
)
from .runtime_owner_protocol import (
    RUNTIME_OWNER_PROTOCOL_VERSION,
    RuntimeOwnerProtocolError,
    validate_request,
    validate_response,
)
from .runtime_owner_transport import (
    RuntimeOwnerAcceptTimeout,
    RuntimeOwnerTransportError,
    RuntimeOwnerUnixConnection,
    RuntimeOwnerUnixListener,
    remove_stale_unix_endpoint,
)

logger = logging.getLogger(__name__)


class RuntimeOwnerError(RuntimeError):
    """The Runtime Owner could not be started or operated safely."""


class RuntimeOwnerRemoteError(RuntimeOwnerError):
    """A Runtime Owner request failed remotely."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class RuntimeOwner:
    """Own one canonical Toolbox application for the lifetime of this process."""

    def __init__(
        self,
        state_path: str | os.PathLike[str],
        *,
        application_factory: Callable[[], Any],
        dispatcher: Callable[[Any, str, dict[str, Any]], Mapping[str, Any]] | None = None,
        shutdown_callback: Callable[[Any], None] | None = None,
    ) -> None:
        if not callable(application_factory):
            raise TypeError("application_factory must be callable.")
        if dispatcher is not None and not callable(dispatcher):
            raise TypeError("dispatcher must be callable.")
        if not callable(shutdown_callback):
            raise TypeError("shutdown_callback is required to stop owned child processes safely.")
        self.paths = RuntimeOwnerPaths.for_state_path(state_path)
        self.application_factory = application_factory
        self.dispatcher = dispatcher
        self.shutdown_callback = shutdown_callback
        self.application: Any = None
        self.identity: dict[str, Any] | None = None
        self._lock: RuntimeOwnerLock | None = None
        self._listener: RuntimeOwnerUnixListener | None = None
        self._stop_requested = threading.Event()
        self._accept_lock = threading.Lock()
        self._request_condition = threading.Condition()
        self._active_requests = 0
        self._draining = False
        self._shutdown_in_progress = False
        self._request_executor: ThreadPoolExecutor | None = None
        self._started = False
        self._closed = False
        self._shutdown_complete = False
        self._shutdown_lock = threading.Lock()
        self._close_lock = threading.Lock()

    @property
    def started(self) -> bool:
        return self._started and not self._closed

    def start(self) -> "RuntimeOwner":
        """Acquire ownership, build the graph once, and publish its endpoint."""
        if self._closed:
            raise RuntimeOwnerError("A closed Runtime Owner cannot be restarted.")
        if self._started:
            return self
        lock: RuntimeOwnerLock | None = None
        listener: RuntimeOwnerUnixListener | None = None
        try:
            lock = acquire_runtime_owner_lock(self.paths)
            try:
                self.paths.capability_file.lstat()
            except FileNotFoundError:
                create_owner_capability(self.paths)
            else:
                read_owner_capability(self.paths)

            # The exclusive kernel lock proves no live owner can be using this
            # endpoint. Only then may a private stale socket be removed.
            remove_stale_unix_endpoint(self.paths)
            application = self.application_factory()
            listener = RuntimeOwnerUnixListener.bind(self.paths)
            identity = build_owner_identity(
                endpoint={"transport": "unix", "address": str(listener.path)}
            )
            write_owner_identity(self.paths, identity)
        except Exception as exc:
            if listener is not None:
                try:
                    listener.close()
                except Exception:
                    logger.exception("Could not clean up a partially started Runtime Owner endpoint.")
            if lock is not None:
                try:
                    lock.release()
                except Exception:
                    logger.exception("Could not release a failed Runtime Owner startup lock.")
            if isinstance(exc, (RuntimeOwnerAlreadyRunning, RuntimeOwnerLockError,
                                RuntimeOwnerIdentityError, RuntimeOwnerTransportError)):
                raise
            raise RuntimeOwnerError("Runtime Owner startup failed.") from exc

        self._lock = lock
        self._listener = listener
        self.application = application
        self.identity = identity
        self._started = True
        return self

    def serve_forever(self) -> None:
        """Serve authenticated requests concurrently until shutdown is requested.

        Each connection gets a bounded worker so a long-running Tool operation
        cannot prevent another client from issuing cancellation, status, or
        shutdown requests. The executor is drained before application cleanup.
        """
        if not self._started:
            self.start()
        listener = self._listener
        if listener is None:
            raise RuntimeOwnerError("Runtime Owner endpoint is unavailable.")
        listener.socket.settimeout(0.5)
        executor = ThreadPoolExecutor(
            max_workers=16, thread_name_prefix="runtime-owner-request"
        )
        self._request_executor = executor
        try:
            while not self._stop_requested.is_set():
                try:
                    with self._accept_lock:
                        connection = listener.accept_authenticated(self.paths)
                    executor.submit(self._serve_connection, connection)
                except RuntimeOwnerAcceptTimeout:
                    continue
                except (RuntimeOwnerTransportError, RuntimeOwnerProtocolError):
                    if not self._stop_requested.is_set():
                        logger.warning(
                            "Rejected or failed Runtime Owner IPC connection.",
                            exc_info=True,
                        )
        finally:
            # A shutdown response is sent before the stop flag is set. Wait for
            # all already accepted requests to finish before tearing down the
            # canonical application graph.
            executor.shutdown(wait=True, cancel_futures=False)
            self._request_executor = None
            self.close()

    def serve_once(self) -> bool:
        """Accept and handle one authenticated connection synchronously."""
        if not self.started or self._listener is None:
            raise RuntimeOwnerError("Runtime Owner is not running.")
        try:
            with self._accept_lock:
                connection = self._listener.accept_authenticated(self.paths)
        except RuntimeOwnerAcceptTimeout:
            return False
        self._serve_connection(connection)
        return True

    def _serve_connection(self, connection: RuntimeOwnerUnixConnection) -> None:
        with connection:
            request = validate_request(connection.receive())
            operation = request["operation"]
            payload = request["payload"]
            stopping = False
            try:
                if operation == "owner.ping":
                    result = {
                        "owner_id": self.identity["owner_id"],
                        "pid": self.identity["pid"],
                        "process_identity": self.identity["process_identity"],
                        "protocol_version": RUNTIME_OWNER_PROTOCOL_VERSION,
                        "application_ready": self.application is not None,
                    }
                elif operation == "owner.shutdown":
                    if payload:
                        raise RuntimeOwnerError("owner.shutdown does not accept a payload.")
                    self._begin_draining()
                    try:
                        self._shutdown_application()
                    except Exception:
                        self._finish_shutdown_attempt(success=False)
                        raise
                    self._finish_shutdown_attempt(success=True)
                    result = {"stopping": True}
                    stopping = True
                else:
                    with self._request_condition:
                        if self._draining:
                            raise RuntimeOwnerRemoteError(
                                "owner_stopping",
                                "Runtime Owner is draining and does not accept new operations.",
                            )
                        self._active_requests += 1
                    try:
                        if self.dispatcher is None:
                            raise RuntimeOwnerRemoteError(
                                "operation_not_supported",
                                "Runtime Owner operation is not supported."
                            )
                        dispatched = self.dispatcher(self.application, operation, payload)
                        if not isinstance(dispatched, Mapping):
                            raise RuntimeOwnerError(
                                "Runtime Owner operation returned an invalid result."
                            )
                        result = dict(dispatched)
                    finally:
                        with self._request_condition:
                            self._active_requests -= 1
                            self._request_condition.notify_all()
                response = {
                    "version": RUNTIME_OWNER_PROTOCOL_VERSION,
                    "request_id": request["request_id"],
                    "ok": True,
                    "result": result,
                    "error": None,
                }
            except Exception as exc:
                code = getattr(exc, "code", "operation_failed")
                if not isinstance(code, str) or not code:
                    code = "operation_failed"
                message = str(exc).strip() or "Runtime Owner operation failed."
                response = {
                    "version": RUNTIME_OWNER_PROTOCOL_VERSION,
                    "request_id": request["request_id"],
                    "ok": False,
                    "result": None,
                    "error": {"code": code, "message": message},
                }
            connection.send(validate_response(response))
        if stopping:
            self._stop_requested.set()

    def _begin_draining(self) -> None:
        """Reject new mutations and wait for accepted work before shutdown."""
        with self._request_condition:
            if self._shutdown_in_progress:
                raise RuntimeOwnerRemoteError(
                    "owner_stopping", "Runtime Owner shutdown is already in progress."
                )
            self._draining = True
            self._shutdown_in_progress = True
            while self._active_requests:
                self._request_condition.wait()

    def _finish_shutdown_attempt(self, *, success: bool) -> None:
        with self._request_condition:
            self._shutdown_in_progress = False
            if success:
                self._draining = True
            self._request_condition.notify_all()

    def _shutdown_application(self) -> None:
        """Run the host's strict child-process cleanup exactly once."""
        with self._shutdown_lock:
            if self._shutdown_complete or self.application is None:
                return
            try:
                self.shutdown_callback(self.application)
            except Exception as exc:
                logger.exception("Runtime Owner application shutdown did not complete cleanly.")
                raise RuntimeOwnerRemoteError(
                    "shutdown_failed",
                    "Runtime Owner could not safely stop all owned child processes.",
                ) from exc
            self._shutdown_complete = True

    def close(self) -> None:
        """Stop accepting requests only after application cleanup succeeds.

        If child-process cleanup fails, the listener and singleton lock remain
        owned so a second Runtime Owner cannot start against uncertain children.
        """
        with self._close_lock:
            if self._closed:
                return
            try:
                self._shutdown_application()
            except RuntimeOwnerRemoteError as exc:
                raise RuntimeOwnerError(str(exc)) from exc
            self._closed = True
            self._stop_requested.set()
            failure: Exception | None = None
            listener, self._listener = self._listener, None
            if listener is not None:
                try:
                    listener.close()
                except Exception as exc:
                    failure = exc
            lock, self._lock = self._lock, None
            if lock is not None:
                try:
                    lock.release()
                except Exception as exc:
                    failure = failure or exc
            if failure is not None:
                raise RuntimeOwnerError("Runtime Owner endpoint or lock cleanup failed.") from failure

    def __enter__(self) -> "RuntimeOwner":
        return self.start()

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()


class RuntimeOwnerClient:
    """One-request authenticated client for the local Runtime Owner."""

    def __init__(
        self, state_path: str | os.PathLike[str], *, timeout: float = 2.0
    ) -> None:
        self.paths = RuntimeOwnerPaths.for_state_path(state_path)
        self.timeout = timeout

    def call(self, operation: str, payload: Mapping[str, Any] | None = None) -> dict[str, Any]:
        if not isinstance(operation, str) or not operation or len(operation) > 128:
            raise ValueError("Runtime Owner operation name is invalid.")
        body = {} if payload is None else dict(payload)
        request_id = uuid.uuid4().hex
        request = {
            "version": RUNTIME_OWNER_PROTOCOL_VERSION,
            "request_id": request_id,
            "operation": operation,
            "payload": body,
        }
        with RuntimeOwnerUnixConnection.connect_authenticated(
            self.paths, timeout=self.timeout
        ) as connection:
            connection.send(request)
            response = validate_response(connection.receive())
        if response["request_id"] != request_id:
            raise RuntimeOwnerProtocolError("Runtime Owner response does not match the request.")
        if not response["ok"]:
            error = response["error"]
            raise RuntimeOwnerRemoteError(error["code"], error["message"])
        return response["result"]


__all__ = [
    "RuntimeOwnerError",
    "RuntimeOwnerRemoteError",
    "RuntimeOwner",
    "RuntimeOwnerClient",
]
