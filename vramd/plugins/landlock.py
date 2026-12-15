"""Landlock filesystem enforcement for the Linux plugin sandbox.

This module applies restrictions to the calling thread and its future children.
Call it in the single-threaded sandbox bootstrap, before importing plugin code.
It is not a process launcher and must never be treated as a substitute for the
Bubblewrap mount namespace.
"""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
import platform
import stat
from typing import Final

from .sandbox_policy import FilesystemAccess, SandboxPolicy


_LANDLOCK_CREATE_RULESET_VERSION: Final = 1
_LANDLOCK_RULE_PATH_BENEATH: Final = 1
_LANDLOCK_SYSCALL_CREATE_RULESET: Final = 444
_LANDLOCK_SYSCALL_ADD_RULE: Final = 445
_LANDLOCK_SYSCALL_RESTRICT_SELF: Final = 446
_PR_SET_NO_NEW_PRIVS: Final = 38

# Filesystem rights from linux/landlock.h, grouped by ABI introduction.
_FS_BASE: Final = (
    (1 << 0)   # EXECUTE
    | (1 << 1) # WRITE_FILE
    | (1 << 2) # READ_FILE
    | (1 << 3) # READ_DIR
    | (1 << 4) # REMOVE_DIR
    | (1 << 5) # REMOVE_FILE
    | (1 << 6) # MAKE_CHAR
    | (1 << 7) # MAKE_DIR
    | (1 << 8) # MAKE_REG
    | (1 << 9) # MAKE_SOCK
    | (1 << 10) # MAKE_FIFO
    | (1 << 11) # MAKE_BLOCK
    | (1 << 12) # MAKE_SYM
)
_FS_REFER: Final = 1 << 13       # ABI 2
_FS_TRUNCATE: Final = 1 << 14    # ABI 3
_FS_IOCTL_DEV: Final = 1 << 15  # ABI 5


class LandlockError(RuntimeError):
    """Landlock could not enforce the requested filesystem policy."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class _RulesetAttr(ctypes.Structure):
    _fields_ = [("handled_access_fs", ctypes.c_uint64)]


class _PathBeneathAttr(ctypes.Structure):
    _fields_ = [
        ("allowed_access", ctypes.c_uint64),
        ("parent_fd", ctypes.c_int),
    ]


def _syscall_number(operation: str) -> int:
    """Return the architecture's syscall number for a named Landlock operation."""
    machine = platform.machine().lower()
    if machine not in {"x86_64", "amd64", "aarch64", "arm64", "riscv64"}:
        raise LandlockError("unsupported_architecture", "Landlock syscall numbers are unknown for this architecture.")
    numbers = {
        "create_ruleset": _LANDLOCK_SYSCALL_CREATE_RULESET,
        "add_rule": _LANDLOCK_SYSCALL_ADD_RULE,
        "restrict_self": _LANDLOCK_SYSCALL_RESTRICT_SELF,
    }
    try:
        return numbers[operation]
    except KeyError as exc:
        raise ValueError(f"Unknown Landlock operation: {operation}") from exc


def query_landlock_abi() -> int:
    """Return the running kernel's Landlock ABI or fail with a stable code."""
    if platform.system().lower() != "linux":
        raise LandlockError("unsupported_platform", "Landlock is available only on Linux.")
    libc = ctypes.CDLL(None, use_errno=True)
    syscall = libc.syscall
    syscall.restype = ctypes.c_long
    result = syscall(
        ctypes.c_long(_syscall_number("create_ruleset")),
        ctypes.c_void_p(),
        ctypes.c_size_t(0),
        ctypes.c_uint(_LANDLOCK_CREATE_RULESET_VERSION),
    )
    if result < 0:
        error = ctypes.get_errno()
        raise LandlockError("landlock_unavailable", f"Landlock ABI query failed: {os.strerror(error)}.")
    return int(result)


def _handled_rights(abi: int) -> int:
    if isinstance(abi, bool) or not isinstance(abi, int) or abi < 1:
        raise LandlockError("landlock_unavailable", "A valid Landlock ABI version is required.")
    rights = _FS_BASE
    if abi >= 2:
        rights |= _FS_REFER
    if abi >= 3:
        rights |= _FS_TRUNCATE
    if abi >= 5:
        rights |= _FS_IOCTL_DEV
    return rights


def _grant_path_fd(raw_path: str) -> int:
    """Open a grant root without following symlinks in any path component."""
    path = Path(raw_path)
    if not path.is_absolute():
        raise LandlockError("invalid_grant_path", "Landlock grant paths must be absolute.")
    flags = os.O_PATH | os.O_CLOEXEC | os.O_NOFOLLOW
    try:
        current_fd = os.open(path.anchor, flags)
        try:
            parts = path.parts[1:]
            for index, part in enumerate(parts):
                next_fd = os.open(part, flags, dir_fd=current_fd)
                component_info = os.fstat(next_fd)
                if stat.S_ISLNK(component_info.st_mode):
                    os.close(next_fd)
                    raise LandlockError(
                        "symlink_grant_path",
                        "Landlock grant paths cannot contain symbolic links.",
                    )
                if index < len(parts) - 1 and not stat.S_ISDIR(component_info.st_mode):
                    os.close(next_fd)
                    raise LandlockError(
                        "invalid_grant_path",
                        "Landlock grant path parent components must be directories.",
                    )
                os.close(current_fd)
                current_fd = next_fd
            info = os.fstat(current_fd)
            if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise LandlockError(
                    "unsupported_grant_path",
                    "Landlock grants must target regular files or directories.",
                )
            result_fd = current_fd
            current_fd = -1
            return result_fd
        finally:
            if current_fd >= 0:
                os.close(current_fd)
    except LandlockError:
        raise
    except OSError as exc:
        raise LandlockError("grant_path_unavailable", "A requested Landlock grant path is unavailable.") from exc


def _ensure_single_threaded() -> None:
    try:
        task_entries = tuple(Path("/proc/self/task").iterdir())
    except OSError as exc:
        raise LandlockError("thread_state_unavailable", "Cannot verify the sandbox bootstrap thread state.") from exc
    if len(task_entries) != 1:
        raise LandlockError("multithreaded_bootstrap", "Landlock must be applied before additional threads are created.")


def apply_landlock_policy(policy: SandboxPolicy) -> None:
    """Apply policy filesystem grants to the current process and future children.

    Unlisted filesystem access is denied for all rights handled by the detected
    ABI. Read/write grants are additive only within their exact path hierarchy.
    The Bubblewrap mount namespace must independently expose only intended paths.
    """
    if not isinstance(policy, SandboxPolicy):
        raise TypeError("policy must be a SandboxPolicy.")
    _ensure_single_threaded()
    version = query_landlock_abi()
    handled = _handled_rights(version)

    libc = ctypes.CDLL(None, use_errno=True)
    syscall = libc.syscall
    syscall.restype = ctypes.c_long
    attr = _RulesetAttr(handled_access_fs=handled)
    ruleset_fd = syscall(
        ctypes.c_long(_syscall_number("create_ruleset")),
        ctypes.byref(attr),
        ctypes.c_size_t(ctypes.sizeof(attr)),
        ctypes.c_uint(0),
    )
    if ruleset_fd < 0:
        error = ctypes.get_errno()
        raise LandlockError("ruleset_creation_failed", f"Could not create Landlock ruleset: {os.strerror(error)}.")

    opened_fds: list[int] = []
    try:
        for grant in policy.filesystem:
            if grant.access == FilesystemAccess.DENIED:
                continue
            path_fd = _grant_path_fd(grant.path)
            opened_fds.append(path_fd)
            info = os.fstat(path_fd)
            is_directory = stat.S_ISDIR(info.st_mode)
            allowed = (1 << 0) | (1 << 2)  # EXECUTE | READ_FILE
            if is_directory:
                allowed |= 1 << 3  # READ_DIR
            if grant.access == FilesystemAccess.READ_WRITE:
                allowed |= 1 << 1  # WRITE_FILE
                if is_directory:
                    allowed |= (1 << 4) | (1 << 5) | (1 << 7) | (1 << 8) | (1 << 9) | (1 << 10) | (1 << 12)
                    if version >= 2:
                        allowed |= _FS_REFER
                if version >= 3:
                    allowed |= _FS_TRUNCATE
            rule = _PathBeneathAttr(allowed_access=allowed & handled, parent_fd=path_fd)
            result = syscall(
                ctypes.c_long(_syscall_number("add_rule")),
                ctypes.c_int(ruleset_fd),
                ctypes.c_int(_LANDLOCK_RULE_PATH_BENEATH),
                ctypes.byref(rule),
                ctypes.c_uint(0),
            )
            if result < 0:
                error = ctypes.get_errno()
                raise LandlockError("rule_addition_failed", f"Could not add Landlock path rule: {os.strerror(error)}.")

        if libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
            error = ctypes.get_errno()
            raise LandlockError("no_new_privs_failed", f"Could not enable no_new_privs: {os.strerror(error)}.")
        result = syscall(
            ctypes.c_long(_syscall_number("restrict_self")),
            ctypes.c_int(ruleset_fd),
            ctypes.c_uint(0),
        )
        if result < 0:
            error = ctypes.get_errno()
            raise LandlockError("restriction_failed", f"Could not enforce Landlock ruleset: {os.strerror(error)}.")
    finally:
        for fd in opened_fds:
            os.close(fd)
        os.close(ruleset_fd)


__all__ = ["LandlockError", "apply_landlock_policy", "query_landlock_abi"]
