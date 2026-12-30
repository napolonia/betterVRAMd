"""Bounded JSON-RPC stdio connection for an owned Linux plugin process.

The connection consumes the process stdout exclusively as protocol data and
writes requests to stdin. stderr remains separate and is never parsed as RPC.
"""
from __future__ import annotations

import logging
import subprocess
from queue import Empty, Queue
import threading
import time
from typing import Any

from .linux_launcher import LinuxPluginProcess
from .rpc import (
    MAX_MESSAGE_BYTES,
    PluginRPCError,
    PluginRPCProtocolError,
    PluginRPCRemoteError,
    read_message,
    write_message,
)


logger = logging.getLogger(__name__)

_EOF = object()
_MAX_QUEUED_MESSAGES = 64


class LinuxPluginRPCConnection:
    """Adapt an authenticated Linux process to PluginProcessConnection."""

    def __init__(self, launched: LinuxPluginProcess) -> None:
        if not isinstance(launched, LinuxPluginProcess):
            raise TypeError("launched must be an authenticated LinuxPluginProcess.")
        process = launched.process
        if process.stdin is None or process.stdout is None:
            launched.close_channel()
            raise ValueError("Plugin process must expose dedicated stdin and stdout pipes.")
        self._launched = launched
        self._process = process
        self._stdin = process.stdin
        self._stdout = process.stdout
        self._messages: Queue[Any] = Queue(maxsize=_MAX_QUEUED_MESSAGES)
        self._write_lock = threading.Lock()
        self._request_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._next_id = 1
        self._active_request_id: int | None = None
        self._closed = False
        self._reader_error: BaseException | None = None
        self._reader = threading.Thread(
            target=self._read_loop,
            name=f"bettervramd-plugin-rpc-{launched.pid}",
            daemon=True,
        )
        self._reader.start()

    @property
    def pid(self) -> int:
        return self._launched.pid

    @property
    def credential_channel(self):
        return self._launched.credential_channel

    @property
    def diagnostics(self) -> str:
        """Return the bounded trusted-launch/plugin stderr tail for diagnosis."""
        return self._launched.diagnostics()

    def _publish(self, item: Any) -> None:
        try:
            self._messages.put(item, timeout=1.0)
        except Exception as exc:
            self._reader_error = PluginRPCProtocolError(
                "Plugin exceeded the bounded unsolicited-message queue."
            )
            try:
                self._messages.put_nowait(_EOF)
            except Exception:
                pass

    def _read_loop(self) -> None:
        try:
            while True:
                message = read_message(self._stdout, max_bytes=MAX_MESSAGE_BYTES)
                if message is None:
                    self._publish(_EOF)
                    return
                # A plugin may answer host requests only. Server-initiated
                # requests/notifications are not part of this host contract.
                if "method" in message:
                    raise PluginRPCProtocolError(
                        "Plugin sent an unsolicited JSON-RPC request or notification."
                    )
                self._publish(message)
        except BaseException as exc:
            self._reader_error = exc
            self._publish(_EOF)

    def _write(self, message: dict[str, Any]) -> None:
        with self._state_lock:
            if self._closed:
                raise PluginRPCError("Plugin RPC connection is closed.")
        try:
            with self._write_lock:
                write_message(self._stdin, message, max_bytes=MAX_MESSAGE_BYTES)
        except Exception:
            raise

    @property
    def active_request_id(self) -> int | None:
        with self._state_lock:
            return self._active_request_id

    def request(
        self, method: str, params: dict[str, Any], *, timeout: float | None = None,
        on_started: Any = None,
    ) -> Any:
        if not isinstance(method, str) or not method.strip():
            raise ValueError("method must be a non-empty string.")
        if not isinstance(params, dict):
            raise TypeError("params must be an object.")
        if timeout is not None and (
            isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0
        ):
            raise ValueError("timeout must be a positive number or None.")
        # One outstanding request keeps response correlation deterministic.
        # Notifications may still be written concurrently for cancellation.
        deadline = time.monotonic() + float(timeout) if timeout is not None else None
        with self._request_lock:
            request_id = self._next_id
            self._next_id += 1
            with self._state_lock:
                self._active_request_id = request_id
            try:
                self._write({
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": method,
                    "params": params,
                })
                if on_started is not None:
                    if not callable(on_started):
                        raise TypeError("on_started must be callable.")
                    on_started()
                while True:
                    try:
                        wait_interval = 0.1
                        if deadline is not None:
                            remaining = deadline - time.monotonic()
                            if remaining <= 0:
                                raise TimeoutError(
                                    f"Plugin RPC request {method!r} timed out."
                                ) from None
                            wait_interval = min(wait_interval, remaining)
                        message = self._messages.get(timeout=wait_interval)
                    except Empty:
                        exit_code = self._process.poll()
                        if exit_code is not None:
                            raise PluginRPCError(
                                f"Plugin process exited during RPC request with code {exit_code}."
                            )
                        if deadline is not None and time.monotonic() >= deadline:
                            raise TimeoutError(
                                f"Plugin RPC request {method!r} timed out."
                            ) from None
                        continue
                    if message is _EOF:
                        detail = self._reader_error
                        if detail is not None:
                            raise PluginRPCError(f"Plugin RPC reader failed: {detail}") from detail
                        exit_code = self._process.poll()
                        if exit_code is None:
                            try:
                                exit_code = self._process.wait(timeout=0.1)
                            except subprocess.TimeoutExpired:
                                exit_code = None
                        if exit_code is not None:
                            raise PluginRPCError(
                                f"Plugin process exited during RPC request with code {exit_code}."
                            )
                        raise PluginRPCError("Plugin closed its RPC output before replying.")
                    if message.get("id") != request_id:
                        raise PluginRPCProtocolError(
                            "Plugin RPC response ID does not match the outstanding request."
                        )
                    if "error" in message:
                        error = message["error"]
                        raise PluginRPCRemoteError(error["code"], error["message"], error.get("data"))
                    return message["result"]
            finally:
                with self._state_lock:
                    if self._active_request_id == request_id:
                        self._active_request_id = None

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        if not isinstance(method, str) or not method.strip():
            raise ValueError("method must be a non-empty string.")
        if params is not None and not isinstance(params, dict):
            raise TypeError("params must be an object or None.")
        self._write({
            "jsonrpc": "2.0",
            "method": method,
            "params": {} if params is None else params,
        })

    def poll(self) -> int | None:
        return self._process.poll()

    def wait(self, *, timeout: float) -> int:
        try:
            result = int(self._process.wait(timeout=timeout))
            self._launched.cleanup_resources()
            return result
        except subprocess.TimeoutExpired:
            raise TimeoutError("Plugin process did not exit before the deadline.") from None

    def terminate(self) -> None:
        logger.warning(
            "Plugin %s pid %s: process connection is sending SIGTERM",
            self._launched.credential_channel.plugin_id,
            self.pid,
        )
        self._process.terminate()

    def kill(self) -> None:
        logger.error(
            "Plugin %s pid %s: process connection is sending SIGKILL",
            self._launched.credential_channel.plugin_id,
            self.pid,
        )
        if self._launched.resource_scope is not None:
            try:
                self._launched.resource_scope.kill_all()
            finally:
                try:
                    self._process.kill()
                except ProcessLookupError:
                    pass
        else:
            self._process.kill()

    def close(self) -> None:
        with self._state_lock:
            if self._closed:
                return
            self._closed = True
        self._launched.close_channel()
        if self._process.poll() is not None:
            try:
                self._launched.cleanup_resources()
            except Exception:
                pass
        self._launched.close_diagnostics()
        for stream in (self._stdin, self._stdout):
            try:
                stream.close()
            except OSError:
                pass
        if self._reader.is_alive() and threading.current_thread() is not self._reader:
            self._reader.join(timeout=0.25)


__all__ = ["LinuxPluginRPCConnection"]
