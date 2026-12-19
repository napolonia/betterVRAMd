"""Trusted application-owned launch inputs for a local Integration process."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


class IntegrationLaunchError(ValueError):
    """Invalid trusted Integration launch inputs."""


@dataclass(frozen=True, slots=True)
class IntegrationLaunchSpec:
    """Launch a package-owned Python entrypoint with private package dependencies.

    The interpreter is selected by the application. The entrypoint and isolated
    dependency directory belong to the installed .bvrplugin package.
    """

    executable: str
    argv: tuple[str, ...]
    cwd: str
    package_root: str
    dependency_root: str

    def __post_init__(self) -> None:
        if not isinstance(self.executable, str) or not Path(self.executable).is_absolute():
            raise IntegrationLaunchError("Integration Python executable must be an absolute path.")
        if not isinstance(self.argv, tuple) or not self.argv:
            raise IntegrationLaunchError("Integration argv must be a non-empty tuple.")
        if not isinstance(self.argv[0], str) or not Path(self.argv[0]).is_absolute():
            raise IntegrationLaunchError("Integration entrypoint must be an absolute path.")
        if any(not isinstance(item, str) or chr(0) in item for item in self.argv):
            raise IntegrationLaunchError("Integration argv must contain NUL-free strings.")
        for value, label in (
            (self.cwd, "working directory"),
            (self.package_root, "package root"),
            (self.dependency_root, "dependency root"),
        ):
            if not isinstance(value, str) or not Path(value).is_absolute():
                raise IntegrationLaunchError(f"Integration {label} must be an absolute path.")
            if chr(0) in value:
                raise IntegrationLaunchError(f"Integration {label} must be NUL-free.")


__all__ = ["IntegrationLaunchError", "IntegrationLaunchSpec"]
