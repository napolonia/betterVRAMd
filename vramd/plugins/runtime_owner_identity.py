"""Secure filesystem identity primitives for the local runtime owner.

This module deliberately does not start, stop, or attach to an owner. It only
establishes the private per-installation directory and the authenticated owner
identity material used by the later IPC server/client slices.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hmac
import json
import os
from pathlib import Path
import secrets
import stat
import uuid
from typing import Any


RUNTIME_OWNER_IDENTITY_VERSION = 1
_CAPABILITY_BYTES = 32
_IDENTITY_FILE = "owner.json"
_CAPABILITY_FILE = "owner.capability"


class RuntimeOwnerIdentityError(RuntimeError):
    """The runtime-owner identity directory or material is unsafe or invalid."""


@dataclass(frozen=True, slots=True)
class RuntimeOwnerPaths:
    """Canonical private paths associated with one Installation Manager state."""

    directory: Path
    identity_file: Path
    capability_file: Path

    @classmethod
    def for_state_path(cls, state_path: str | os.PathLike[str]) -> "RuntimeOwnerPaths":
        state_file = Path(state_path).expanduser().absolute()
        return cls(
            directory=state_file.parent / ".runtime-owner",
            identity_file=state_file.parent / ".runtime-owner" / _IDENTITY_FILE,
            capability_file=state_file.parent / ".runtime-owner" / _CAPABILITY_FILE,
        )


def ensure_private_runtime_directory(paths: RuntimeOwnerPaths) -> Path:
    """Create/check a non-symlink directory private to the current OS user."""
    directory = paths.directory
    try:
        directory.mkdir(mode=0o700, parents=False, exist_ok=True)
        info = directory.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise RuntimeOwnerIdentityError(
                "Runtime-owner directory must be a real directory, not a link."
            )
        if os.name == "posix":
            if info.st_uid != os.geteuid():
                raise RuntimeOwnerIdentityError(
                    "Runtime-owner directory is not owned by the current OS user."
                )
            os.chmod(directory, 0o700)
            info = directory.stat()
            if stat.S_IMODE(info.st_mode) & 0o077:
                raise RuntimeOwnerIdentityError(
                    "Runtime-owner directory permissions are not private."
                )
    except RuntimeOwnerIdentityError:
        raise
    except OSError as exc:
        raise RuntimeOwnerIdentityError(
            "Runtime-owner directory is unavailable."
        ) from exc
    return directory


def _validate_private_regular_file(path: Path, *, expected_size: int | None = None) -> os.stat_result:
    try:
        info = path.lstat()
    except OSError as exc:
        raise RuntimeOwnerIdentityError("Runtime-owner identity material is unavailable.") from exc
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise RuntimeOwnerIdentityError("Runtime-owner identity material must be a regular file.")
    if os.name == "posix":
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise RuntimeOwnerIdentityError("Runtime-owner identity material is not private to the current OS user.")
    if expected_size is not None and info.st_size != expected_size:
        raise RuntimeOwnerIdentityError("Runtime-owner capability has an invalid size.")
    return info


def create_owner_capability(paths: RuntimeOwnerPaths) -> bytes:
    """Create a fresh 256-bit capability; never replace existing owner material."""
    ensure_private_runtime_directory(paths)
    capability = secrets.token_bytes(_CAPABILITY_BYTES)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(paths.capability_file, flags, 0o600)
        try:
            with os.fdopen(descriptor, "wb", closefd=True) as stream:
                stream.write(capability)
                stream.flush()
                os.fsync(stream.fileno())
        except Exception:
            # The exclusive file remains as an invalid artifact; fail closed.
            raise
    except FileExistsError as exc:
        raise RuntimeOwnerIdentityError(
            "Runtime-owner capability already exists; refusing to replace it."
        ) from exc
    except OSError as exc:
        raise RuntimeOwnerIdentityError("Could not create runtime-owner capability.") from exc
    _validate_private_regular_file(paths.capability_file, expected_size=_CAPABILITY_BYTES)
    return capability


def read_owner_capability(paths: RuntimeOwnerPaths) -> bytes:
    """Read an existing capability only after validating its file identity."""
    ensure_private_runtime_directory(paths)
    _validate_private_regular_file(paths.capability_file, expected_size=_CAPABILITY_BYTES)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(paths.capability_file, flags)
        with os.fdopen(descriptor, "rb", closefd=True) as stream:
            value = stream.read(_CAPABILITY_BYTES + 1)
    except OSError as exc:
        raise RuntimeOwnerIdentityError("Could not read runtime-owner capability.") from exc
    if len(value) != _CAPABILITY_BYTES:
        raise RuntimeOwnerIdentityError("Runtime-owner capability has an invalid size.")
    return value


def verify_owner_capability(paths: RuntimeOwnerPaths, supplied: bytes) -> bool:
    """Compare a presented capability without leaking timing information."""
    if not isinstance(supplied, bytes) or len(supplied) != _CAPABILITY_BYTES:
        return False
    try:
        expected = read_owner_capability(paths)
    except RuntimeOwnerIdentityError:
        return False
    return hmac.compare_digest(expected, supplied)


def current_process_identity(pid: int | None = None) -> str:
    """Return a PID-reuse-resistant process start identity for this platform."""
    process_id = os.getpid() if pid is None else pid
    if type(process_id) is not int or process_id < 1:
        raise RuntimeOwnerIdentityError("Runtime-owner process ID is invalid.")
    if sys_platform_linux():
        try:
            stat_text = Path(f"/proc/{process_id}/stat").read_text(encoding="ascii")
            # comm is parenthesized and may itself contain spaces or ')'.
            fields = stat_text[stat_text.rfind(")") + 2 :].split()
            start_ticks = fields[19]  # proc stat field 22, starttime.
            boot_id = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
            if not start_ticks.isdigit() or not boot_id:
                raise ValueError("invalid proc identity")
            return f"linux:{boot_id}:{start_ticks}"
        except (OSError, IndexError, ValueError) as exc:
            raise RuntimeOwnerIdentityError(
                "Could not establish a reliable Linux process start identity."
            ) from exc
    if os.name == "nt":
        return _windows_process_identity(process_id)
    raise RuntimeOwnerIdentityError(
        "Reliable process start identity is not implemented on this platform."
    )


def sys_platform_linux() -> bool:
    return os.name == "posix" and Path("/proc/sys/kernel/random/boot_id").exists()


def _windows_process_identity(process_id: int) -> str:
    """Use the kernel process creation FILETIME to distinguish PID reuse."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    open_process = kernel32.OpenProcess
    open_process.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    open_process.restype = wintypes.HANDLE
    get_times = kernel32.GetProcessTimes
    get_times.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
    ]
    get_times.restype = wintypes.BOOL
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL

    handle = open_process(0x1000, False, process_id)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        raise RuntimeOwnerIdentityError("Could not inspect runtime-owner process identity.")
    try:
        created = wintypes.FILETIME()
        exited = wintypes.FILETIME()
        kernel = wintypes.FILETIME()
        user = wintypes.FILETIME()
        if not get_times(handle, created, exited, kernel, user):
            raise RuntimeOwnerIdentityError("Could not read runtime-owner process start time.")
        ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime
        return f"windows:{ticks}"
    finally:
        close_handle(handle)


def build_owner_identity(*, endpoint: dict[str, str]) -> dict[str, Any]:
    """Build the validated identity record for the current owner process."""
    if not isinstance(endpoint, dict) or set(endpoint) != {"transport", "address"}:
        raise RuntimeOwnerIdentityError("Runtime-owner endpoint descriptor is invalid.")
    if any(not isinstance(value, str) or not value or len(value) > 512 for value in endpoint.values()):
        raise RuntimeOwnerIdentityError("Runtime-owner endpoint descriptor is invalid.")
    return {
        "version": RUNTIME_OWNER_IDENTITY_VERSION,
        "owner_id": str(uuid.uuid4()),
        "pid": os.getpid(),
        "process_identity": current_process_identity(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "endpoint": dict(endpoint),
    }


def validate_owner_identity(value: Any) -> dict[str, Any]:
    """Validate persisted identity data; never treat malformed state as stale."""
    required = {"version", "owner_id", "pid", "process_identity", "created_at", "endpoint"}
    if not isinstance(value, dict) or set(value) != required:
        raise RuntimeOwnerIdentityError("Runtime-owner identity record is malformed.")
    if type(value["version"]) is not int or value["version"] != RUNTIME_OWNER_IDENTITY_VERSION:
        raise RuntimeOwnerIdentityError("Runtime-owner identity version is unsupported.")
    try:
        uuid.UUID(value["owner_id"])
    except (TypeError, ValueError, AttributeError) as exc:
        raise RuntimeOwnerIdentityError("Runtime-owner identity ID is invalid.") from exc
    if type(value["pid"]) is not int or value["pid"] < 1:
        raise RuntimeOwnerIdentityError("Runtime-owner process ID is invalid.")
    if not isinstance(value["process_identity"], str) or not value["process_identity"]:
        raise RuntimeOwnerIdentityError("Runtime-owner process identity is invalid.")
    if not isinstance(value["created_at"], str) or not value["created_at"]:
        raise RuntimeOwnerIdentityError("Runtime-owner creation timestamp is invalid.")
    endpoint = value["endpoint"]
    if (
        not isinstance(endpoint, dict)
        or set(endpoint) != {"transport", "address"}
        or any(not isinstance(item, str) or not item or len(item) > 512 for item in endpoint.values())
    ):
        raise RuntimeOwnerIdentityError("Runtime-owner endpoint descriptor is invalid.")
    return value


def write_owner_identity(paths: RuntimeOwnerPaths, identity: dict[str, Any]) -> None:
    """Atomically publish a validated identity record inside the private directory."""
    ensure_private_runtime_directory(paths)
    record = validate_owner_identity(identity)
    temporary = paths.directory / f".owner-{uuid.uuid4().hex}.tmp"
    payload = json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(temporary, flags, 0o600)
        with os.fdopen(descriptor, "wb", closefd=True) as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        _validate_private_regular_file(temporary)
        os.replace(temporary, paths.identity_file)
        _validate_private_regular_file(paths.identity_file)
    except (OSError, RuntimeOwnerIdentityError) as exc:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        if isinstance(exc, RuntimeOwnerIdentityError):
            raise
        raise RuntimeOwnerIdentityError("Could not publish runtime-owner identity.") from exc


def read_owner_identity(paths: RuntimeOwnerPaths) -> dict[str, Any]:
    """Read and validate the owner record; malformed state is an error, not absence."""
    ensure_private_runtime_directory(paths)
    _validate_private_regular_file(paths.identity_file)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(paths.identity_file, flags)
        with os.fdopen(descriptor, "rb", closefd=True) as stream:
            raw = stream.read(16 * 1024 + 1)
    except OSError as exc:
        raise RuntimeOwnerIdentityError("Could not read runtime-owner identity.") from exc
    if len(raw) > 16 * 1024:
        raise RuntimeOwnerIdentityError("Runtime-owner identity record is oversized.")
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeOwnerIdentityError("Runtime-owner identity record is not valid JSON.") from exc
    return validate_owner_identity(value)


__all__ = [
    "RUNTIME_OWNER_IDENTITY_VERSION",
    "RuntimeOwnerIdentityError",
    "RuntimeOwnerPaths",
    "ensure_private_runtime_directory",
    "create_owner_capability",
    "read_owner_capability",
    "verify_owner_capability",
    "current_process_identity",
    "build_owner_identity",
    "validate_owner_identity",
    "write_owner_identity",
    "read_owner_identity",
]
