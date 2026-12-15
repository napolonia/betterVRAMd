"""Transactional Bubblewrap process creation with private credential IPC.

This is the narrow OS launch primitive for Slice 23. Callers build the trusted
Bubblewrap command from the child descriptor supplied to the command factory.
Only that child endpoint is inherited; the host endpoint is authenticated to
the exact spawned PID before a process handle is returned.
"""
from __future__ import annotations

from dataclasses import dataclass
import subprocess
from collections.abc import Callable, Sequence
from typing import Any

from .cgroup_v2 import CgroupV2ResourceScope, build_cgroup_exec_wrapper
from .unix_credential_channel import (
    UnixPluginCredentialChannel,
    create_unix_credential_channel,
)


class LinuxPluginLaunchError(RuntimeError):
    """A sandbox process could not be created and authenticated safely."""


@dataclass(slots=True)
class LinuxPluginProcess:
    """Owned Bubblewrap process and its authenticated private credential channel."""

    process: Any
    credential_channel: UnixPluginCredentialChannel
    resource_scope: CgroupV2ResourceScope | None = None

    def cleanup_resources(self) -> None:
        if self.resource_scope is not None:
            self.resource_scope.cleanup_after_exit()

    @property
    def pid(self) -> int:
        return int(self.process.pid)

    def close_channel(self) -> None:
        self.credential_channel.close()


def _stop_failed_child(process: Any, *, timeout: float) -> None:
    """Reap a child after failed authentication without masking the launch error."""
    try:
        if process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=timeout)
            return
        except subprocess.TimeoutExpired:
            pass
        process.kill()
        process.wait(timeout=timeout)
    except Exception:
        # The caller still receives a launch failure. A process handle is never
        # returned for an unauthenticated child.
        pass


def spawn_bubblewrap_plugin(
    plugin_id: str,
    command_factory: Callable[[int], Sequence[str]],
    *,
    environment: dict[str, str] | None = None,
    cwd: str | None = None,
    authenticate_timeout: float = 5.0,
    cleanup_timeout: float = 2.0,
    popen_factory: Callable[..., Any] = subprocess.Popen,
    resource_scope: CgroupV2ResourceScope | None = None,
    cgroup_helper_executable: str | None = None,
) -> LinuxPluginProcess:
    """Create the credential socketpair, spawn Bubblewrap, and authenticate PID.

    command_factory receives the child socket FD and must return the complete
    trusted Bubblewrap argv containing --preserve-fd for that exact descriptor.
    The host endpoint is never inherited. The child endpoint is closed in the
    parent immediately after Popen returns, including exceptional paths.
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
    try:
        child_fd = child_endpoint.fileno()
        command = tuple(command_factory(child_fd))
        if not command or any(not isinstance(item, str) or "\x00" in item for item in command):
            raise LinuxPluginLaunchError("Trusted Bubblewrap command is invalid.")
        if "--preserve-fd" not in command:
            raise LinuxPluginLaunchError("Bubblewrap command does not preserve the credential descriptor.")
        preserve_index = command.index("--preserve-fd")
        if preserve_index + 1 >= len(command) or command[preserve_index + 1] != str(child_fd):
            raise LinuxPluginLaunchError("Bubblewrap credential descriptor does not match the child endpoint.")
        if command.count("--preserve-fd") != 1:
            raise LinuxPluginLaunchError("Bubblewrap command contains an unexpected credential descriptor.")
        spawn_command = command
        inherited_fds = [child_fd]
        if resource_scope is not None:
            spawn_command = build_cgroup_exec_wrapper(
                command,
                python_executable=cgroup_helper_executable,
                cgroup_procs_fd=resource_scope.procs_fd,
            )
            inherited_fds.append(resource_scope.procs_fd)
        process = popen_factory(
            spawn_command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd="/" if cwd is None else cwd,
            env={} if environment is None else environment,
            close_fds=True,
            pass_fds=tuple(inherited_fds),
            bufsize=0,
        )
    except Exception as exc:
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
        if resource_scope is not None:
            resource_scope.close_placement_fd()

    try:
        if not isinstance(process.pid, int) or process.pid <= 0:
            raise LinuxPluginLaunchError("Spawned Bubblewrap process has an invalid PID.")
        channel.authenticate_peer(timeout=float(authenticate_timeout), expected_pid=process.pid)
        if process.poll() is not None:
            raise LinuxPluginLaunchError("Sandbox process exited during credential authentication.")
        return LinuxPluginProcess(process, channel, resource_scope)
    except Exception as exc:
        channel.close()
        _stop_failed_child(process, timeout=float(cleanup_timeout))
        if resource_scope is not None:
            try:
                resource_scope.cleanup_after_exit()
            except Exception:
                pass
        if isinstance(exc, LinuxPluginLaunchError):
            raise
        raise LinuxPluginLaunchError("Sandbox process failed credential peer authentication.") from exc


__all__ = [
    "LinuxPluginLaunchError",
    "LinuxPluginProcess",
    "spawn_bubblewrap_plugin",
]
