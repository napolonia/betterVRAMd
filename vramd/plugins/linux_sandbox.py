"""Linux sandbox prerequisite detection.

This module probes the host's real Bubblewrap, namespace, Landlock, seccomp,
and cgroup capabilities. It does not launch plugins and does not claim that a
sandbox is enforced. The production launcher consumes this report and must
fail closed when a required primitive is missing.
"""
from __future__ import annotations

import ctypes
import ctypes.util
from dataclasses import dataclass
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess


class LinuxSandboxProbeError(RuntimeError):
    """The Linux sandbox prerequisite probe could not be completed safely."""


@dataclass(frozen=True, slots=True)
class LinuxSandboxCapabilities:
    platform: str
    bubblewrap_path: str | None
    bubblewrap_version: str | None
    namespace_probe_passed: bool
    landlock_abi: int | None
    seccomp_library: str | None
    cgroup2_controllers: tuple[str, ...]
    failure_code: str | None = None
    namespace_error: str | None = None

    @property
    def ready_for_backend(self) -> bool:
        """Whether the minimum kernel/userspace primitives are present."""
        return (
            self.platform == "linux"
            and self.bubblewrap_path is not None
            and self.bubblewrap_version is not None
            and self.namespace_probe_passed
            and self.landlock_abi is not None
            and self.landlock_abi >= 1
            and self.seccomp_library is not None
        )


def _trusted_executable(path: str | os.PathLike[str]) -> Path:
    candidate = Path(path)
    if not candidate.is_absolute():
        raise LinuxSandboxProbeError("Bubblewrap executable path must be absolute.")
    try:
        info = candidate.lstat()
    except OSError as exc:
        raise LinuxSandboxProbeError("Bubblewrap executable is unavailable.") from exc
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise LinuxSandboxProbeError("Bubblewrap must be a regular, non-symlink executable.")
    if not os.access(candidate, os.X_OK):
        raise LinuxSandboxProbeError("Bubblewrap is not executable.")
    if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise LinuxSandboxProbeError("Bubblewrap must not be group- or world-writable.")
    if info.st_uid not in (0, os.geteuid()):
        raise LinuxSandboxProbeError("Bubblewrap must be owned by root or the current user.")
    return candidate.resolve(strict=True)


def _probe_landlock_abi() -> int | None:
    """Query Landlock with LANDLOCK_CREATE_RULESET_VERSION, not kernel strings."""
    machine = platform.machine().lower()
    if machine not in {"x86_64", "amd64", "aarch64", "arm64", "riscv64"}:
        return None
    libc = ctypes.CDLL(None, use_errno=True)
    syscall = getattr(libc, "syscall", None)
    if syscall is None:
        return None
    syscall.restype = ctypes.c_long
    # landlock_create_ruleset is syscall 444 on the supported Linux ABIs.
    result = syscall(ctypes.c_long(444), ctypes.c_void_p(), ctypes.c_size_t(0), ctypes.c_uint(1))
    if result < 0:
        return None
    return int(result)


def _probe_seccomp_library() -> str | None:
    library = ctypes.util.find_library("seccomp")
    if not library:
        return None
    try:
        ctypes.CDLL(library)
    except OSError:
        return None
    return library


def _probe_bubblewrap(executable: Path, *, timeout: float) -> tuple[str, bool, str | None]:
    env = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"}
    try:
        version = subprocess.run(
            [str(executable), "--version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
            timeout=timeout,
            env=env,
            close_fds=True,
            text=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise LinuxSandboxProbeError("Bubblewrap version probe failed.") from exc
    if not version or len(version) > 128:
        raise LinuxSandboxProbeError("Bubblewrap returned an invalid version string.")

    # This executes only the host's trusted /usr/bin/true. It verifies the
    # namespace and mount operations that the plugin backend will depend on.
    command: list[str] = [
        str(executable),
        "--unshare-user",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--unshare-net",
        "--disable-userns",
        "--ro-bind", "/usr", "/usr",
        # /usr/bin/true is dynamically linked on common distributions. Its
        # ELF interpreter and shared libraries live under /lib and /lib64;
        # without these mounts execve reports ENOENT even though the binary
        # itself is present. /lib64 is optional on usr-merged systems.
        "--ro-bind", "/lib", "/lib",
        "--ro-bind-try", "/lib64", "/lib64",
        "--proc", "/proc",
        "--dev", "/dev",
        "--",
        "/usr/bin/true",
    ]
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            env=env,
            close_fds=True,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        diagnostic = f"Bubblewrap namespace probe could not run: {type(exc).__name__}."
        return version, False, diagnostic
    if result.returncode == 0:
        return version, True, None
    # Keep only a bounded diagnostic from the trusted Bubblewrap executable.
    diagnostic = result.stderr.decode("utf-8", errors="replace").strip()
    diagnostic = " ".join(diagnostic.split())[:500] or f"Bubblewrap exited with status {result.returncode}."
    return version, False, diagnostic


def _read_cgroup2_controllers(path: str | os.PathLike[str] = "/sys/fs/cgroup/cgroup.controllers") -> tuple[str, ...]:
    try:
        values = Path(path).read_text(encoding="ascii").split()
    except (OSError, UnicodeError):
        return ()
    allowed = {"cpu", "memory", "pids", "io", "cpuset"}
    return tuple(sorted(set(values) & allowed))


def probe_linux_sandbox(
    bubblewrap_executable: str | os.PathLike[str] | None = None,
    *,
    timeout: float = 5.0,
) -> LinuxSandboxCapabilities:
    """Probe actual Linux sandbox prerequisites without starting plugin code.

    A successful result is prerequisite detection only. The eventual backend
    must still apply and verify every restriction before launching a plugin.
    """
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0 or timeout > 30:
        raise ValueError("timeout must be a positive number no greater than 30 seconds.")
    if not platform.system().lower() == "linux":
        return LinuxSandboxCapabilities(
            platform=platform.system().lower(),
            bubblewrap_path=None,
            bubblewrap_version=None,
            namespace_probe_passed=False,
            landlock_abi=None,
            seccomp_library=None,
            cgroup2_controllers=(),
            failure_code="unsupported_platform",
        )

    requested = bubblewrap_executable
    if requested is None:
        requested = shutil.which("bwrap")
    if requested is None:
        return LinuxSandboxCapabilities(
            platform="linux", bubblewrap_path=None, bubblewrap_version=None,
            namespace_probe_passed=False, landlock_abi=_probe_landlock_abi(),
            seccomp_library=_probe_seccomp_library(),
            cgroup2_controllers=_read_cgroup2_controllers(),
            failure_code="bubblewrap_missing",
        )

    try:
        executable = _trusted_executable(requested)
        version, namespace_ok, namespace_error = _probe_bubblewrap(executable, timeout=float(timeout))
    except LinuxSandboxProbeError:
        raise

    landlock_abi = _probe_landlock_abi()
    seccomp_library = _probe_seccomp_library()
    controllers = _read_cgroup2_controllers()
    failure = None
    if not namespace_ok:
        failure = "required_namespaces_unavailable"
    elif landlock_abi is None or landlock_abi < 1:
        failure = "landlock_unavailable"
    elif seccomp_library is None:
        failure = "libseccomp_unavailable"

    return LinuxSandboxCapabilities(
        platform="linux",
        bubblewrap_path=str(executable),
        bubblewrap_version=version,
        namespace_probe_passed=namespace_ok,
        landlock_abi=landlock_abi,
        seccomp_library=seccomp_library,
        cgroup2_controllers=controllers,
        failure_code=failure,
        namespace_error=namespace_error,
    )


__all__ = [
    "LinuxSandboxCapabilities",
    "LinuxSandboxProbeError",
    "probe_linux_sandbox",
]
