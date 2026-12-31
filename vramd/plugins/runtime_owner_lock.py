"""Cross-process singleton lock for the local runtime owner."""
from __future__ import annotations

import errno
import os
from pathlib import Path
import stat

from .runtime_owner_identity import (
    RuntimeOwnerIdentityError,
    RuntimeOwnerPaths,
    ensure_private_runtime_directory,
)


class RuntimeOwnerLockError(RuntimeError):
    """The runtime-owner singleton lock could not be acquired safely."""


class RuntimeOwnerAlreadyRunning(RuntimeOwnerLockError):
    """Another process currently holds the runtime-owner singleton lock."""


class RuntimeOwnerLock:
    """An OS-held exclusive lock whose lifetime is the owner process lifetime."""

    def __init__(self, descriptor: int, path: Path) -> None:
        self._descriptor = descriptor
        self.path = path
        self._released = False

    @property
    def held(self) -> bool:
        return not self._released and self._descriptor >= 0

    def release(self) -> None:
        """Release the OS lock and close its descriptor; safe to call once."""
        if self._released:
            return
        descriptor = self._descriptor
        self._released = True
        self._descriptor = -1
        try:
            if os.name == "nt":
                import msvcrt

                os.lseek(descriptor, 0, os.SEEK_SET)
                msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(descriptor, fcntl.LOCK_UN)
        except OSError as exc:
            os.close(descriptor)
            raise RuntimeOwnerLockError("Runtime-owner singleton lock could not be released.") from exc
        os.close(descriptor)

    def __enter__(self) -> "RuntimeOwnerLock":
        if not self.held:
            raise RuntimeOwnerLockError("Runtime-owner singleton lock is no longer held.")
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.release()


def acquire_runtime_owner_lock(paths: RuntimeOwnerPaths) -> RuntimeOwnerLock:
    """Acquire the per-installation owner lock without blocking.

    The lock file intentionally persists after release. Ownership is represented
    only by the kernel lock, never by file existence or stale PID contents.
    """
    try:
        ensure_private_runtime_directory(paths)
    except RuntimeOwnerIdentityError as exc:
        raise RuntimeOwnerLockError(str(exc)) from exc

    lock_path = paths.directory / "owner.lock"
    descriptor = -1
    locked = False
    try:
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0)
        flags |= getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(lock_path, flags, 0o600)
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise RuntimeOwnerLockError("Runtime-owner lock target must be a regular file.")
        if os.name == "posix":
            if info.st_uid != os.geteuid():
                raise RuntimeOwnerLockError("Runtime-owner lock is not owned by the current OS user.")
            os.fchmod(descriptor, 0o600)
        else:
            if info.st_size == 0:
                os.write(descriptor, b"\0")
                os.fsync(descriptor)
            os.lseek(descriptor, 0, os.SEEK_SET)

        if os.name == "nt":
            import msvcrt

            try:
                msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeOwnerAlreadyRunning(
                    "Another process already owns this runtime."
                ) from exc
        else:
            import fcntl

            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeOwnerAlreadyRunning(
                    "Another process already owns this runtime."
                ) from exc
        locked = True
        return RuntimeOwnerLock(descriptor, lock_path)
    except (RuntimeOwnerLockError, RuntimeOwnerAlreadyRunning):
        raise
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise RuntimeOwnerLockError(
                "Runtime-owner lock target must be a regular file."
            ) from exc
        raise RuntimeOwnerLockError("Runtime-owner singleton lock is unavailable.") from exc
    finally:
        if descriptor >= 0 and not locked:
            os.close(descriptor)


__all__ = [
    "RuntimeOwnerLockError",
    "RuntimeOwnerAlreadyRunning",
    "RuntimeOwnerLock",
    "acquire_runtime_owner_lock",
]
