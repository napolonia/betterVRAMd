"""Trusted application-owned launch inputs for a local Integration process."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from collections.abc import Sequence


class IntegrationLaunchError(ValueError):
    """Invalid trusted Integration launch inputs."""


@dataclass(frozen=True, slots=True)
class IntegrationLaunchSpec:
    """Python console-script launch inputs resolved by the application.

    The interpreter and script path are absolute application-selected paths.
    The script is executed in-process by the trusted sandbox bootstrap so the
    child does not need exec/fork permission after seccomp is installed.
    """

    executable: str
    argv: tuple[str, ...]
    cwd: str = "/"

    def __post_init__(self) -> None:
        if not isinstance(self.executable, str) or not Path(self.executable).is_absolute():
            raise IntegrationLaunchError("Integration Python executable must be an absolute path.")
        if not isinstance(self.argv, tuple) or not self.argv:
            raise IntegrationLaunchError("Integration argv must be a non-empty tuple.")
        if not isinstance(self.argv[0], str) or not Path(self.argv[0]).is_absolute():
            raise IntegrationLaunchError("Integration console-script path must be absolute.")
        if any(not isinstance(item, str) or chr(0) in item for item in self.argv):
            raise IntegrationLaunchError("Integration argv must contain NUL-free strings.")
        if not isinstance(self.cwd, str) or not Path(self.cwd).is_absolute():
            raise IntegrationLaunchError("Integration working directory must be absolute.")
        if chr(0) in self.executable or chr(0) in self.cwd:
            raise IntegrationLaunchError("Integration paths must be NUL-free.")


__all__ = ["IntegrationLaunchError", "IntegrationLaunchSpec"]
