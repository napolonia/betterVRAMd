"""Delegated cgroup v2 resource scopes for Linux plugin processes.

Only an application-configured delegated cgroup root is accepted. This module
never enables controllers or writes to the cgroup hierarchy above that root.
The returned cgroup.procs descriptor is intended for the trusted exec wrapper,
which moves itself into the leaf cgroup before execve(Bubblewrap).
"""
from __future__ import annotations

from dataclasses import dataclass
import logging
import os
from pathlib import Path
import re
import stat
import time
import uuid
from collections.abc import Sequence

from .sandbox_policy import SandboxResourceLimits


class CgroupV2Error(RuntimeError):
    """A delegated cgroup v2 resource scope cannot be prepared safely."""


logger = logging.getLogger(__name__)


_MOUNT_ESCAPE = re.compile(r"\\([0-7]{3})")



_CGROUP_EXEC_SOURCE = r'''
import os
import sys

fd = int(sys.argv[1])
argv = sys.argv[3:]
if not argv:
    raise SystemExit("missing trusted command")
payload = (str(os.getpid()) + "\n").encode("ascii")
written = os.write(fd, payload)
os.close(fd)
if written != len(payload):
    raise SystemExit("short cgroup placement write")
os.execv(argv[0], argv)
'''


def build_cgroup_exec_wrapper(
    command: Sequence[str],
    *,
    python_executable: str | os.PathLike[str],
    cgroup_procs_fd: int,
) -> tuple[str, ...]:
    """Wrap a trusted command so its PID enters cgroup before execve(command)."""
    if not isinstance(command, (tuple, list)) or not command or any(
        not isinstance(item, str) or not item or "\x00" in item for item in command
    ):
        raise CgroupV2Error("Trusted command must be a non-empty argument sequence.")
    interpreter = Path(python_executable)
    if not interpreter.is_absolute():
        raise CgroupV2Error("Cgroup placement helper interpreter must be absolute.")
    if isinstance(cgroup_procs_fd, bool) or not isinstance(cgroup_procs_fd, int) or cgroup_procs_fd < 3:
        raise CgroupV2Error("Cgroup placement descriptor must be an integer >= 3.")
    return (
        str(interpreter), "-I", "-c", _CGROUP_EXEC_SOURCE,
        str(cgroup_procs_fd), "--", *command,
    )

def _unescape_mount_field(value: str) -> str:
    return _MOUNT_ESCAPE.sub(lambda match: chr(int(match.group(1), 8)), value)


def _find_cgroup2_mount(path: Path, mountinfo_path: str | os.PathLike[str]) -> Path:
    try:
        lines = Path(mountinfo_path).read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise CgroupV2Error("Could not inspect the cgroup mount table.") from exc
    for line in lines:
        fields = line.split()
        try:
            separator = fields.index("-")
        except ValueError:
            continue
        if separator + 1 >= len(fields) or fields[separator + 1] != "cgroup2":
            continue
        mountpoint = Path(_unescape_mount_field(fields[4]))
        try:
            path.relative_to(mountpoint)
        except ValueError:
            continue
        return mountpoint
    raise CgroupV2Error("Configured resource root is not on a cgroup v2 mount.")


def _real_directory(path: Path, *, label: str) -> Path:
    if not path.is_absolute() or any(part == ".." for part in path.parts):
        raise CgroupV2Error(f"{label} must be an absolute path without traversal.")
    try:
        absolute = path.absolute()
        resolved = absolute.resolve(strict=True)
        if resolved != absolute:
            raise CgroupV2Error(f"{label} cannot contain symbolic links.")
        current = Path(absolute.anchor)
        for part in absolute.parts[1:]:
            current /= part
            info = current.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                raise CgroupV2Error(f"{label} must contain only real directories.")
        return resolved
    except CgroupV2Error:
        raise
    except OSError as exc:
        raise CgroupV2Error(f"{label} is unavailable.") from exc


def _write_limit(path: Path, value: int) -> None:
    try:
        with path.open("w", encoding="ascii") as stream:
            stream.write(f"{value}\n")
        actual = path.read_text(encoding="ascii").strip()
    except OSError as exc:
        raise CgroupV2Error(f"Could not apply cgroup limit {path.name}.") from exc
    if actual != str(value):
        raise CgroupV2Error(f"Kernel did not retain the requested {path.name} limit.")


@dataclass(slots=True)
class CgroupV2ResourceScope:
    """One per-process cgroup leaf and its pre-opened placement descriptor."""

    path: Path
    _procs_fd: int
    _cleaned: bool = False

    @property
    def procs_fd(self) -> int:
        if self._cleaned or self._procs_fd < 0:
            raise CgroupV2Error("Resource scope placement descriptor is closed.")
        return self._procs_fd

    @classmethod
    def create(
        cls,
        delegated_root: str | os.PathLike[str],
        plugin_id: str,
        limits: SandboxResourceLimits,
        *,
        mountinfo_path: str | os.PathLike[str] = "/proc/self/mountinfo",
    ) -> "CgroupV2ResourceScope":
        if not isinstance(limits, SandboxResourceLimits):
            raise TypeError("limits must be SandboxResourceLimits.")
        if limits.memory_bytes is None and limits.process_count is None:
            raise CgroupV2Error("A cgroup scope requires a memory or process-count limit.")
        if not isinstance(plugin_id, str) or not plugin_id or "\x00" in plugin_id:
            raise CgroupV2Error("plugin_id must be a non-empty string.")
        root = _real_directory(Path(delegated_root), label="Delegated cgroup root")
        mountpoint = _find_cgroup2_mount(root, mountinfo_path)
        if root == mountpoint:
            raise CgroupV2Error("The cgroup filesystem root itself is not an acceptable delegation.")
        root_info = root.stat()
        if root_info.st_uid != os.geteuid() or root_info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            raise CgroupV2Error("Delegated cgroup root must be owned by the application user and not group/world writable.")
        if not os.access(root, os.R_OK | os.W_OK | os.X_OK):
            raise CgroupV2Error("Delegated cgroup root is not readable and writable.")
        required = set()
        if limits.memory_bytes is not None:
            required.add("memory")
        if limits.process_count is not None:
            required.add("pids")
        try:
            available = set((root / "cgroup.controllers").read_text(encoding="ascii").split())
            enabled = {
                item.lstrip("+") for item in
                (root / "cgroup.subtree_control").read_text(encoding="ascii").split()
            }
            cgroup_type = (root / "cgroup.type").read_text(encoding="ascii").strip()
        except OSError as exc:
            raise CgroupV2Error("Delegated cgroup root is missing required v2 control files.") from exc
        if not required.issubset(available) or not required.issubset(enabled):
            missing = ", ".join(sorted(required - (available & enabled)))
            raise CgroupV2Error(f"Delegated cgroup root has not enabled required controllers: {missing}.")
        if cgroup_type != "domain":
            raise CgroupV2Error("Delegated cgroup root must be a domain cgroup.")

        safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", plugin_id)[:48] or "plugin"
        child = root / f"bettervramd-{safe_id}-{uuid.uuid4().hex}"
        try:
            child.mkdir(mode=0o700)
            if limits.memory_bytes is not None:
                _write_limit(child / "memory.max", limits.memory_bytes)
            if limits.process_count is not None:
                _write_limit(child / "pids.max", limits.process_count)
            if not (child / "cgroup.kill").exists():
                raise CgroupV2Error("Delegated cgroup v2 does not expose cgroup.kill for process-tree cleanup.")
            fd = os.open(child / "cgroup.procs", os.O_WRONLY | getattr(os, "O_CLOEXEC", 0))
        except Exception as exc:
            try:
                # A partially prepared leaf is safe to remove only while empty.
                if child.exists():
                    (child / "cgroup.procs").read_text(encoding="ascii")
                    child.rmdir()
            except OSError:
                pass
            if isinstance(exc, CgroupV2Error):
                raise
            raise CgroupV2Error("Could not create and configure the per-plugin cgroup.") from exc
        return cls(path=child, _procs_fd=fd)

    def close_placement_fd(self) -> None:
        if self._procs_fd >= 0:
            os.close(self._procs_fd)
            self._procs_fd = -1

    def kill_all(self) -> None:
        """Ask the kernel to SIGKILL every process in this cgroup subtree."""
        if self._cleaned:
            return
        try:
            members = (self.path / "cgroup.procs").read_text(encoding="ascii").split()
        except OSError:
            members = None
        if members:
            logger.warning(
                "Plugin cgroup %s: cgroup.kill will SIGKILL remaining PIDs %s",
                self.path,
                ",".join(members),
            )
        elif members == []:
            logger.debug("Plugin cgroup %s: cgroup.kill requested with no remaining members", self.path)
        else:
            logger.warning("Plugin cgroup %s: member list unavailable before cgroup.kill", self.path)
        try:
            with (self.path / "cgroup.kill").open("w", encoding="ascii") as stream:
                stream.write("1")
        except OSError as exc:
            raise CgroupV2Error("Could not terminate the plugin cgroup process tree.") from exc

    def cleanup_after_exit(self, *, timeout: float = 2.0) -> None:
        """Kill residual descendants and wait for the kernel to empty the leaf."""
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0 or timeout > 30:
            raise ValueError("timeout must be positive and no greater than 30 seconds.")
        if self._cleaned:
            return
        self.close_placement_fd()
        self.kill_all()
        deadline = time.monotonic() + float(timeout)
        while True:
            try:
                members = (self.path / "cgroup.procs").read_text(encoding="ascii").split()
            except OSError as exc:
                raise CgroupV2Error("Could not inspect plugin cgroup membership during cleanup.") from exc
            if not members:
                self.cleanup()
                return
            if time.monotonic() >= deadline:
                raise CgroupV2Error("Plugin cgroup still contains processes after forced process-tree cleanup.")
            time.sleep(0.02)

    def cleanup(self) -> None:
        """Remove the leaf only after every process has left it."""
        if self._cleaned:
            return
        try:
            self.close_placement_fd()
            members = (self.path / "cgroup.procs").read_text(encoding="ascii").split()
            if members:
                raise CgroupV2Error("Cannot remove a resource scope while processes remain in it.")
            self.path.rmdir()
            self._cleaned = True
        except CgroupV2Error:
            raise
        except OSError as exc:
            raise CgroupV2Error("Could not remove the empty per-plugin cgroup.") from exc


__all__ = ["CgroupV2Error", "CgroupV2ResourceScope", "build_cgroup_exec_wrapper"]
