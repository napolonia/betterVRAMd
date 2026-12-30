"""Cross-process coordination for Installation Manager mutations."""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import stat
from typing import Iterator


class InstallationManagerLockError(RuntimeError):
    """The Installation Manager operation lock could not be acquired safely."""


@contextmanager
def installation_manager_operation_lock(state_path: str | os.PathLike[str]) -> Iterator[None]:
    """Serialize journal/package mutations across independent CLI and API processes.

    The lock is advisory and process-scoped. Every application entry point that
    mutates the Installation Manager graph or managed package tree must use the
    same lock path derived from the canonical state-store path.
    """
    state_file = Path(state_path).expanduser().absolute()
    parent = state_file.parent
    try:
        parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        parent_info = parent.lstat()
        if stat.S_ISLNK(parent_info.st_mode) or not stat.S_ISDIR(parent_info.st_mode):
            raise InstallationManagerLockError(
                "Installation Manager lock directory must be a real directory."
            )
        if os.name == "posix":
            os.chmod(parent, 0o700)
    except InstallationManagerLockError:
        raise
    except OSError as exc:
        raise InstallationManagerLockError(
            "Installation Manager lock directory is unavailable."
        ) from exc

    lock_path = parent / (state_file.name + ".lock")
    descriptor = -1
    locked = False
    try:
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0)
        flags |= getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(lock_path, flags, 0o600)
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise InstallationManagerLockError(
                "Installation Manager lock target must be a regular file."
            )
        if os.name == "posix":
            os.fchmod(descriptor, 0o600)

        if os.name == "nt":
            import msvcrt

            if info.st_size == 0:
                os.write(descriptor, b"\0")
                os.fsync(descriptor)
            os.lseek(descriptor, 0, os.SEEK_SET)
            msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(descriptor, fcntl.LOCK_EX)
        locked = True
        yield
    except InstallationManagerLockError:
        raise
    except OSError as exc:
        raise InstallationManagerLockError(
            "Installation Manager operation lock could not be acquired."
        ) from exc
    finally:
        if descriptor >= 0:
            if locked:
                try:
                    if os.name == "nt":
                        import msvcrt

                        os.lseek(descriptor, 0, os.SEEK_SET)
                        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(descriptor, fcntl.LOCK_UN)
                except OSError:
                    pass
            os.close(descriptor)
