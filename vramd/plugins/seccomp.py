"""Linux seccomp enforcement for the plugin sandbox.

The filter uses a default-allow policy with explicit capability denials. It is
one layer of defense in depth: Bubblewrap namespaces, Landlock, a minimal
environment, and resource controls remain independently required. The filter
is loaded with thread synchronization and must be installed before plugin code.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import errno
import os
from pathlib import Path
from typing import Final

from .sandbox_policy import SandboxPolicy


_SCMP_ACT_ALLOW: Final = 0x7FFF0000
_SCMP_ACT_ERRNO: Final = 0x00050000
_SCMP_CMP_MASKED_EQ: Final = 7
_SCMP_FLTATR_CTL_TSYNC: Final = 4
_PR_SET_NO_NEW_PRIVS: Final = 38
_CLONE_THREAD: Final = 0x00010000
_CLONE3_FALLBACK_ERRNO: Final = errno.ENOSYS


class SeccompError(RuntimeError):
    """The requested seccomp policy could not be installed safely."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class _ScmpArgCmp(ctypes.Structure):
    _fields_ = [
        ("arg", ctypes.c_uint),
        ("op", ctypes.c_int),
        ("datum_a", ctypes.c_uint64),
        ("datum_b", ctypes.c_uint64),
    ]


def _load_library() -> ctypes.CDLL:
    # ctypes.util.find_library may depend on PATH (ldconfig/gcc), but the
    # Bubblewrap child deliberately starts with an empty environment. Try its
    # result first, then the stable Linux SONAME so the dynamic loader can
    # resolve libseccomp through the system cache without subprocess helpers.
    discovered = ctypes.util.find_library("seccomp")
    candidates = tuple(dict.fromkeys(
        name for name in (discovered, "libseccomp.so.2", "libseccomp.so")
        if isinstance(name, str) and name
    ))
    library = None
    load_error = None
    for name in candidates:
        try:
            library = ctypes.CDLL(name, use_errno=True)
            break
        except OSError as exc:
            load_error = exc
    if library is None:
        if not candidates:
            raise SeccompError("libseccomp_unavailable", "The libseccomp library is unavailable.")
        raise SeccompError("libseccomp_unavailable", "The libseccomp library could not be loaded.") from load_error

    library.seccomp_init.argtypes = [ctypes.c_uint32]
    library.seccomp_init.restype = ctypes.c_void_p
    library.seccomp_release.argtypes = [ctypes.c_void_p]
    library.seccomp_release.restype = None
    library.seccomp_attr_set.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint]
    library.seccomp_attr_set.restype = ctypes.c_int
    library.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    library.seccomp_syscall_resolve_name.restype = ctypes.c_int
    library.seccomp_rule_add_array.argtypes = [
        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint,
        ctypes.POINTER(_ScmpArgCmp),
    ]
    library.seccomp_rule_add_array.restype = ctypes.c_int
    library.seccomp_load.argtypes = [ctypes.c_void_p]
    library.seccomp_load.restype = ctypes.c_int
    return library


def load_seccomp_library() -> ctypes.CDLL:
    """Load and configure libseccomp before filesystem restrictions are applied."""
    return _load_library()


def _ensure_single_threaded() -> None:
    """Verify thread state while procfs task metadata is still accessible."""
    try:
        tasks = tuple(Path("/proc/self/task").iterdir())
    except OSError as exc:
        raise SeccompError("thread_state_unavailable", "Cannot verify the sandbox bootstrap thread state.") from exc
    if len(tasks) != 1:
        raise SeccompError("multithreaded_bootstrap", "Seccomp must be installed during the single-threaded sandbox bootstrap.")


def verify_single_threaded_bootstrap() -> None:
    """Public bootstrap precheck, performed before Landlock is applied."""
    _ensure_single_threaded()


def _add_deny_rule(
    library: ctypes.CDLL,
    context: int,
    syscall_name: str,
    *,
    error_number: int = errno.EPERM,
    comparison: _ScmpArgCmp | None = None,
) -> None:
    syscall_number = library.seccomp_syscall_resolve_name(syscall_name.encode("ascii"))
    # A syscall absent from this architecture/kernel ABI cannot be invoked by
    # the plugin, so there is no rule to install for it.
    if syscall_number < 0:
        return
    action = _SCMP_ACT_ERRNO | (error_number & 0xFFFF)
    if comparison is None:
        result = library.seccomp_rule_add_array(context, action, syscall_number, 0, None)
    else:
        result = library.seccomp_rule_add_array(
            context, action, syscall_number, 1, ctypes.byref(comparison)
        )
    if result < 0:
        raise SeccompError("rule_addition_failed", f"Could not add seccomp rule for {syscall_name} (libseccomp error {-result}).")


def apply_seccomp_policy(
    policy: SandboxPolicy, *, thread_state_verified: bool = False,
    library: ctypes.CDLL | None = None,
) -> None:
    """Install capability-denial seccomp rules on the current process.

    The filter is default-allow because a Python runtime needs a broad and
    version-dependent syscall surface. It explicitly blocks dangerous kernel
    interfaces and removes networking/process creation when those capabilities
    are not granted by policy. It is not a syscall allowlist.
    """
    if not isinstance(policy, SandboxPolicy):
        raise TypeError("policy must be a SandboxPolicy.")
    if not isinstance(thread_state_verified, bool):
        raise TypeError("thread_state_verified must be a bool.")
    if not thread_state_verified:
        if os.name != "posix" or not Path("/proc/self/task").exists():
            raise SeccompError("unsupported_platform", "Seccomp enforcement requires Linux procfs.")
        _ensure_single_threaded()
    if library is None:
        library = _load_library()
    elif not isinstance(library, ctypes.CDLL):
        raise TypeError("library must be a preloaded ctypes.CDLL or None.")
    context = library.seccomp_init(_SCMP_ACT_ALLOW)
    if not context:
        raise SeccompError("context_creation_failed", "Could not create a seccomp filter context.")

    try:
        # Force synchronization across all threads if a future caller relaxes
        # the single-threaded bootstrap check. Failure is fatal, never ignored.
        result = library.seccomp_attr_set(context, _SCMP_FLTATR_CTL_TSYNC, 1)
        if result < 0:
            raise SeccompError("tsync_unavailable", f"Could not require seccomp thread synchronization (libseccomp error {-result}).")

        always_denied = (
            "ptrace", "mount", "umount2", "pivot_root", "unshare", "setns",
            "bpf", "keyctl", "add_key", "request_key", "userfaultfd",
            "perf_event_open", "kexec_load", "kexec_file_load", "reboot",
            "init_module", "finit_module", "delete_module",
            "open_by_handle_at", "name_to_handle_at", "io_uring_setup",
            "io_uring_enter", "io_uring_register",
        )
        for name in always_denied:
            _add_deny_rule(library, context, name)

        if not policy.network_access:
            for name in (
                "socket", "socketpair", "connect", "bind", "listen",
                "accept", "accept4", "sendto",
                # recvfrom/sendmsg/recvmsg remain available for the one inherited AF_UNIX
                # credential descriptor. Socket creation and network connection
                # syscalls are denied, and the launcher passes no other sockets.
                "shutdown", "getsockname", "getpeername",
                "setsockopt", "getsockopt",
            ):
                _add_deny_rule(library, context, name)

        if not policy.process_execution:
            for name in ("fork", "vfork", "execve", "execveat"):
                _add_deny_rule(library, context, name)
            # Returning ENOSYS encourages libc to fall back to clone on
            # runtimes that use clone3 for thread creation. The clone rule
            # below still denies clones that do not request CLONE_THREAD.
            _add_deny_rule(
                library, context, "clone3",
                error_number=_CLONE3_FALLBACK_ERRNO,
            )
            clone_without_thread = _ScmpArgCmp(
                arg=0,
                op=_SCMP_CMP_MASKED_EQ,
                datum_a=_CLONE_THREAD,
                datum_b=0,
            )
            _add_deny_rule(
                library, context, "clone",
                comparison=clone_without_thread,
            )

        # no_new_privs is irreversible for this process and required before
        # loading an unprivileged seccomp filter.
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
            error = ctypes.get_errno()
            raise SeccompError("no_new_privs_failed", f"Could not enable no_new_privs (errno {error}).")

        result = library.seccomp_load(context)
        if result < 0:
            raise SeccompError("filter_load_failed", f"Could not load seccomp filter (libseccomp error {-result}).")
    finally:
        library.seccomp_release(context)


__all__ = ["SeccompError", "apply_seccomp_policy", "load_seccomp_library", "verify_single_threaded_bootstrap"]
