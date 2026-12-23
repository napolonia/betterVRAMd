"""Transactional Bubblewrap process creation with private credential IPC.

This is the narrow OS launch primitive for Slice 23. Callers build the trusted
Bubblewrap command using the child credential descriptor and status descriptor.
The host endpoint authenticates the actual sender PID using kernel-supplied
SCM_CREDENTIALS. Bubblewrap's status channel is independently required to
confirm that its sandbox child started; its reported PID is not assumed to be
the credential sender when PID-namespace supervision introduces an intermediate
process.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import os
import select
import subprocess
import tempfile
import threading
import time
from queue import Queue
from collections.abc import Callable, Sequence
from typing import Any

from .cgroup_v2 import CgroupV2ResourceScope, build_cgroup_exec_wrapper
from .unix_credential_channel import (
    UnixPluginCredentialChannel,
    create_unix_credential_channel,
)


logger = logging.getLogger(__name__)


class LinuxPluginLaunchError(RuntimeError):
    """A sandbox process could not be created and authenticated safely."""


@dataclass(slots=True)
class LinuxPluginProcess:
    """Owned Bubblewrap process and its authenticated private credential channel."""

    process: Any
    credential_channel: UnixPluginCredentialChannel
    plugin_pid: int
    resource_scope: CgroupV2ResourceScope | None = None
    status_fd: int = -1
    diagnostic_stream: Any = None
    parent_guard_thread: threading.Thread | None = None

    def diagnostics(self) -> str:
        if self.diagnostic_stream is None or self.diagnostic_stream.closed:
            return ""
        self.diagnostic_stream.flush()
        self.diagnostic_stream.seek(0, os.SEEK_END)
        size = self.diagnostic_stream.tell()
        self.diagnostic_stream.seek(max(0, size - 4096))
        return self.diagnostic_stream.read(4096).decode("utf-8", errors="replace").strip()

    def cleanup_resources(self) -> None:
        if self.resource_scope is not None:
            self.resource_scope.cleanup_after_exit()
        if self.status_fd >= 0:
            try:
                os.close(self.status_fd)
            except OSError:
                pass
            self.status_fd = -1
    def close_diagnostics(self) -> None:
        if self.diagnostic_stream is not None and not self.diagnostic_stream.closed:
            self.diagnostic_stream.close()

    @property
    def pid(self) -> int:
        return int(self.process.pid)

    def close_channel(self) -> None:
        self.credential_channel.close()
        if self.process.poll() is not None:
            try:
                self.cleanup_resources()
            except Exception:
                pass


def _stop_failed_child(process: Any, *, timeout: float, plugin_id: str) -> None:
    """Reap a child after failed authentication without masking the launch error."""
    try:
        if process.poll() is not None:
            return
        logger.warning(
            "Plugin %s pid %s: sending SIGTERM after launch authentication failed",
            plugin_id,
            process.pid,
        )
        process.terminate()
        try:
            process.wait(timeout=timeout)
            return
        except subprocess.TimeoutExpired:
            pass
        logger.error(
            "Plugin %s pid %s: sending SIGKILL after launch-cleanup SIGTERM timed out",
            plugin_id,
            process.pid,
        )
        process.kill()
        process.wait(timeout=timeout)
    except Exception:
        # The caller still receives a launch failure. A process handle is never
        # returned for an unauthenticated child.
        pass


def _spawn_with_parent_guard(
    popen_factory: Callable[..., Any],
    command: Sequence[str],
    **popen_kwargs: Any,
) -> tuple[Any, threading.Thread]:
    """Spawn from a thread that remains alive for the child process lifetime.

    Bubblewrap's --die-with-parent uses PR_SET_PDEATHSIG. Linux associates
    that signal with the thread that created the child, so spawning directly
    in a short-lived HTTP handler would kill the sandbox when that handler
    returns. Keep this dedicated creator thread blocked in wait() until the
    Bubblewrap process exits; API shutdown still terminates it through the
    normal plugin host lifecycle.
    """
    result: Queue[tuple[bool, Any]] = Queue(maxsize=1)

    def spawn_and_reap() -> None:
        try:
            process = popen_factory(command, **popen_kwargs)
        except BaseException as exc:
            result.put((False, exc))
            return
        result.put((True, process))
        try:
            process.wait()
        except BaseException:
            # The process handle remains owned by the normal host connection.
            # If waiting fails, ending this thread also ends the PDEATHSIG scope.
            return

    guard = threading.Thread(
        target=spawn_and_reap,
        name="bettervramd-plugin-parent-guard",
        daemon=True,
    )
    guard.start()
    succeeded, value = result.get()
    if not succeeded:
        guard.join()
        raise value
    return value, guard



def spawn_with_parent_guard(
    popen_factory: Callable[..., Any],
    command: Sequence[str],
    **popen_kwargs: Any,
) -> tuple[Any, threading.Thread]:
    """Spawn a child while retaining its Bubblewrap parent-guard thread.

    This lower-level process-ownership primitive is shared by plugin and
    application-owned Integration launch paths. It has no plugin protocol or
    credential-channel behavior.
    """
    return _spawn_with_parent_guard(popen_factory, command, **popen_kwargs)


def spawn_bubblewrap_plugin(
    plugin_id: str,
    command_factory: Callable[[int, int], Sequence[str]],
    *,
    environment: dict[str, str] | None = None,
    cwd: str | None = None,
    authenticate_timeout: float = 15.0,
    cleanup_timeout: float = 2.0,
    popen_factory: Callable[..., Any] = subprocess.Popen,
    resource_scope: CgroupV2ResourceScope | None = None,
    cgroup_helper_executable: str | None = None,
) -> LinuxPluginProcess:
    """Create the credential socketpair, spawn Bubblewrap, and authenticate PID.

    command_factory receives the child socket FD and a Bubblewrap JSON-status
    FD. The credential socket is inherited through subprocess pass_fds, and
    Bubblewrap's JSON status channel confirms sandbox startup. The kernel-
    supplied SCM_CREDENTIALS PID authenticates the actual bootstrap sender;
    Bubblewrap's child-pid status value is not treated as that sender's PID
    because PID-namespace supervision may introduce an intermediate process.
    The host endpoint is never inherited.
    """
    if not callable(command_factory):
        raise TypeError("command_factory must be callable.")
    for name, value in (("authenticate_timeout", authenticate_timeout),
                        ("cleanup_timeout", cleanup_timeout)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0 or value > 30:
            raise ValueError(f"{name} must be greater than zero and no greater than 30 seconds.")
    if resource_scope is not None:
        if not isinstance(resource_scope, CgroupV2ResourceScope):
            raise TypeError("resource_scope must be a CgroupV2ResourceScope or None.")
        if not isinstance(cgroup_helper_executable, str) or not cgroup_helper_executable.startswith("/"):
            raise LinuxPluginLaunchError("A trusted absolute Python interpreter is required for cgroup placement.")
    elif cgroup_helper_executable is not None:
        raise LinuxPluginLaunchError("A cgroup helper interpreter requires a resource scope.")
    try:
        channel, child_endpoint = create_unix_credential_channel(plugin_id)
    except Exception as exc:
        if resource_scope is not None:
            try:
                resource_scope.cleanup()
            except Exception:
                pass
        raise LinuxPluginLaunchError("Private credential channel could not be created.") from exc
    process = None
    status_read_fd = status_write_fd = -1
    try:
        status_read_fd, status_write_fd = os.pipe()
        diagnostic_stream = tempfile.TemporaryFile(mode="w+b")
    except Exception as exc:
        if status_read_fd >= 0:
            os.close(status_read_fd)
        if status_write_fd >= 0:
            os.close(status_write_fd)
        child_endpoint.close()
        channel.close()
        if resource_scope is not None:
            try:
                resource_scope.cleanup()
            except Exception:
                pass
        raise LinuxPluginLaunchError("Bubblewrap startup channels could not be created.") from exc
    try:
        child_fd = child_endpoint.fileno()
        command = tuple(command_factory(child_fd, status_write_fd))
        if not command or any(not isinstance(item, str) or "\x00" in item for item in command):
            raise LinuxPluginLaunchError("Trusted Bubblewrap command is invalid.")
        spawn_command = command
        inherited_fds = [child_fd, status_write_fd]
        if resource_scope is not None:
            spawn_command = build_cgroup_exec_wrapper(
                command,
                python_executable=cgroup_helper_executable,
                cgroup_procs_fd=resource_scope.procs_fd,
            )
            inherited_fds.append(resource_scope.procs_fd)
        process, parent_guard_thread = _spawn_with_parent_guard(
            popen_factory,
            spawn_command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            # Keep bootstrap/Bubblewrap diagnostics without risking a full stderr
            # pipe blocking the child. Before authentication, only trusted
            # launcher/bootstrap code can have written to this stream.
            stderr=diagnostic_stream,
            cwd="/" if cwd is None else cwd,
            env={} if environment is None else environment,
            close_fds=True,
            pass_fds=tuple(inherited_fds),
            bufsize=0,
        )
    except Exception as exc:
        diagnostic_stream.close()
        os.close(status_read_fd)
        channel.close()
        if resource_scope is not None:
            try:
                resource_scope.cleanup()
            except Exception:
                pass
        if isinstance(exc, LinuxPluginLaunchError):
            raise
        raise LinuxPluginLaunchError("Bubblewrap process could not be created.") from exc
    finally:
        child_endpoint.close()
        os.close(status_write_fd)
        if resource_scope is not None:
            resource_scope.close_placement_fd()

    try:
        if not isinstance(process.pid, int) or process.pid <= 0:
            raise LinuxPluginLaunchError("Spawned Bubblewrap process has an invalid PID.")
        # Require Bubblewrap to report successful sandbox startup, but do not
        # equate its child-pid status value with the process that sends the
        # credential hello. With --unshare-pid, Bubblewrap may supervise an
        # intermediate PID-namespace init process. SCM_CREDENTIALS is the
        # kernel-authenticated identity of the actual bootstrap sender.
        _read_bubblewrap_child_pid(status_read_fd, timeout=float(authenticate_timeout))
        # Keep the read end open for the entire Bubblewrap lifetime. With
        # --json-status-fd Bubblewrap may emit a later child-exited record;
        # closing here can deliver SIGPIPE to the supervisor on plugin exit.
        plugin_pid = channel.authenticate_peer(timeout=float(authenticate_timeout))
        if process.poll() is not None:
            raise LinuxPluginLaunchError("Sandbox process exited during credential authentication.")
        launched = LinuxPluginProcess(
            process, channel, plugin_pid, resource_scope, status_read_fd,
            diagnostic_stream, parent_guard_thread,
        )
        status_read_fd = -1
        return launched
    except Exception as exc:
        channel.close()
        _stop_failed_child(process, timeout=float(cleanup_timeout), plugin_id=plugin_id)
        if status_read_fd >= 0:
            os.close(status_read_fd)
        diagnostic_stream.seek(0, 2)
        diagnostic_size = diagnostic_stream.tell()
        diagnostic_stream.seek(max(0, diagnostic_size - 4096))
        diagnostic_text = diagnostic_stream.read(4096).decode("utf-8", errors="replace").strip()
        diagnostic_stream.close()
        if resource_scope is not None:
            try:
                resource_scope.cleanup_after_exit()
            except Exception:
                pass
        if isinstance(exc, LinuxPluginLaunchError):
            detail = f" Trusted launch diagnostics: {diagnostic_text}" if diagnostic_text else ""
            raise LinuxPluginLaunchError(str(exc) + detail) from exc
        detail = f" Trusted launch diagnostics: {diagnostic_text}" if diagnostic_text else ""
        raise LinuxPluginLaunchError(
            "Sandbox process failed credential peer authentication." + detail
        ) from exc


def _read_bubblewrap_child_pid(fd: int, *, timeout: float) -> int:
    """Read Bubblewrap JSON status records until the sandbox child PID appears."""
    deadline = time.monotonic() + timeout
    payload = bytearray()
    total_bytes = 0
    records = 0
    try:
        while True:
            while b"\n" in payload:
                line, remainder = payload.split(b"\n", 1)
                payload = bytearray(remainder)
                if not line:
                    continue
                records += 1
                if records > 16:
                    raise ValueError("Bubblewrap emitted too many startup status records")
                record = json.loads(line.decode("utf-8"))
                if not isinstance(record, dict):
                    raise ValueError("Bubblewrap status record is not a JSON object")
                if "child-pid" not in record:
                    continue
                child_pid = record["child-pid"]
                if isinstance(child_pid, bool) or not isinstance(child_pid, int) or child_pid <= 0:
                    raise ValueError("Bubblewrap child-status record has no valid child PID")
                return child_pid
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("timed out waiting for child status")
            readable, _, _ = select.select([fd], [], [], remaining)
            if not readable:
                raise TimeoutError("timed out waiting for child status")
            chunk = os.read(fd, 1024)
            if not chunk:
                raise OSError("Bubblewrap closed its status channel before reporting the child PID")
            total_bytes += len(chunk)
            if total_bytes > 4096:
                raise ValueError("Bubblewrap startup status exceeds the size limit")
            payload.extend(chunk)
    except (OSError, TimeoutError, ValueError, UnicodeError, json.JSONDecodeError) as exc:
        raise LinuxPluginLaunchError(f"Bubblewrap did not report a valid sandbox child PID: {exc}") from None


__all__ = [
    "LinuxPluginLaunchError",
    "LinuxPluginProcess",
    "spawn_bubblewrap_plugin",
    "spawn_with_parent_guard",
]
