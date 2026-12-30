"""Application-owned subprocess handle for local Integration transports.

This module owns process streams and the authenticated private credential
channel for the child, but contains no credential protocol or JSON-RPC logic.
It leaves stdin/stdout available to the owning Integration transport client.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .linux_launcher import spawn_with_parent_guard


class IntegrationProcessError(RuntimeError):
    """A local Integration subprocess could not be launched or stopped."""


@dataclass(slots=True)
class IntegrationProcess:
    """Own a child process and its three standard streams."""

    process: Any
    stderr_stream: Any
    parent_guard_thread: Any
    credential_channel: Any = None
    status_fd: int = -1
    plugin_pid: int | None = None

    @property
    def pid(self) -> int:
        return int(self.process.pid)

    def poll(self) -> int | None:
        return self.process.poll()

    def wait(self, timeout: float | None = None) -> int:
        return int(self.process.wait(timeout=timeout))

    @property
    def stdin(self) -> Any:
        return self.process.stdin

    @property
    def stdout(self) -> Any:
        return self.process.stdout

    def diagnostics(self, limit: int = 4096) -> str:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("Diagnostic limit must be a positive integer.")
        stream = self.stderr_stream
        if stream is None or stream.closed:
            return ""
        stream.flush()
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(max(0, size - limit))
        return stream.read(limit).decode("utf-8", errors="replace").strip()

    def kill(self) -> None:
        """Immediately kill the Integration process; the owner must reap it."""
        try:
            self.process.kill()
        except ProcessLookupError:
            # The owner still calls wait() to collect the exit status.
            pass

    def terminate(self, *, timeout: float = 2.0) -> int:
        """Request graceful exit, then kill and reap if the child stays alive."""
        _validate_timeout(timeout)
        if self.poll() is not None:
            return self.wait()
        try:
            self.process.terminate()
        except ProcessLookupError:
            return self.wait()
        try:
            return self.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                self.process.kill()
            except ProcessLookupError:
                pass
            return self.wait(timeout=timeout)

    def close(self) -> None:
        """Close owned pipes and diagnostic storage after process termination."""
        if self.poll() is None:
            raise IntegrationProcessError(
                "Cannot close an active Integration process; terminate it first."
            )
        for stream in (self.stdin, self.stdout, self.stderr_stream):
            if stream is not None and not stream.closed:
                stream.close()
        self.stderr_stream = None
        if self.credential_channel is not None:
            self.credential_channel.close()
            self.credential_channel = None
        if self.status_fd >= 0:
            try:
                os.close(self.status_fd)
            except OSError:
                pass
            self.status_fd = -1
        self.parent_guard_thread.join()


def _validate_timeout(value: float) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or value <= 0
        or value > 30
    ):
        raise ValueError("Process timeout must be greater than zero and no greater than 30 seconds.")


def spawn_bubblewrap_integration(
    command: Sequence[str],
    *,
    environment: Mapping[str, str] | None = None,
    cwd: str = "/",
    popen_factory: Callable[..., Any] = subprocess.Popen,
) -> IntegrationProcess:
    """Launch a trusted Bubblewrap argv with independent stdin/stdout/stderr.

    The caller must build and validate the sandbox command from application-
    resolved inputs. No shell is used and no executable lookup is performed.
    stderr is redirected to a temporary file so an unread diagnostics stream
    can never fill a pipe and block the child.
    """
    if isinstance(command, (str, bytes)) or not isinstance(command, Sequence):
        raise TypeError("command must be a non-empty argument sequence.")
    argv = tuple(command)
    if (
        not argv
        or not isinstance(argv[0], str)
        or not Path(argv[0]).is_absolute()
        or any(not isinstance(item, str) or "\x00" in item for item in argv)
    ):
        raise IntegrationProcessError("Command must contain an absolute executable and NUL-free arguments.")
    if not isinstance(cwd, str) or not Path(cwd).is_absolute():
        raise IntegrationProcessError("Working directory must be an absolute path.")
    supplied_environment = {} if environment is None else dict(environment)
    if any(
        not isinstance(key, str)
        or not key
        or "=" in key
        or "\x00" in key
        or not isinstance(value, str)
        or "\x00" in value
        for key, value in supplied_environment.items()
    ):
        raise IntegrationProcessError("Environment must contain NUL-free string keys and values.")

    diagnostics = tempfile.TemporaryFile(mode="w+b")
    process = None
    guard = None
    try:
        process, guard = spawn_with_parent_guard(
            popen_factory,
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=diagnostics,
            cwd=cwd,
            env=supplied_environment,
            close_fds=True,
            bufsize=0,
        )
        if not isinstance(process.pid, int) or process.pid <= 0:
            raise IntegrationProcessError("Spawned Integration process has an invalid PID.")
        if process.stdin is None or process.stdout is None:
            raise IntegrationProcessError("Integration process standard streams were not created.")
        return IntegrationProcess(process, diagnostics, guard)
    except Exception as exc:
        if process is not None and process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=2)
            except Exception:
                try:
                    process.kill()
                    process.wait(timeout=2)
                except Exception:
                    pass
        if process is not None:
            for stream in (getattr(process, "stdin", None), getattr(process, "stdout", None)):
                if stream is not None and not stream.closed:
                    stream.close()
        if guard is not None:
            guard.join()
        diagnostics.close()
        if isinstance(exc, IntegrationProcessError):
            raise
        raise IntegrationProcessError("Integration subprocess could not be created.") from exc


__all__ = [
    "IntegrationProcess",
    "IntegrationProcessError",
    "spawn_bubblewrap_integration",
]
