"""Trusted application-owned launch inputs for a local Integration process."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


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


def resolve_integration_launch_spec(
    *,
    executable: str,
    package_root: str | Path,
    runtime: Mapping[str, object],
    arguments: Sequence[str] = (),
) -> IntegrationLaunchSpec:
    """Resolve a validated component runtime into a package-owned launch spec.

    The manifest selects only a relative Python entrypoint. The application
    supplies the interpreter and arguments; dependencies always come from the
    reserved package-local materialization directory.
    """
    if not isinstance(runtime, Mapping) or runtime.get("kind") != "python":
        raise IntegrationLaunchError("Integration runtime must declare kind 'python'.")
    entrypoint = runtime.get("entrypoint")
    if not isinstance(entrypoint, str):
        raise IntegrationLaunchError("Integration runtime entrypoint must be relative text.")
    relative = PurePosixPath(entrypoint)
    if (
        relative.is_absolute()
        or not relative.parts
        or any(part in {"", ".", ".."} for part in relative.parts)
        or not entrypoint.endswith(".py")
    ):
        raise IntegrationLaunchError("Integration entrypoint must be a safe package-relative Python path.")
    if not isinstance(arguments, Sequence) or isinstance(arguments, (str, bytes)):
        raise IntegrationLaunchError("Integration arguments must be a sequence of strings.")
    if any(not isinstance(item, str) or chr(0) in item for item in arguments):
        raise IntegrationLaunchError("Integration arguments must contain NUL-free strings.")

    root = Path(package_root)
    if not root.is_absolute() or ".." in root.parts:
        raise IntegrationLaunchError("Integration package root must be an absolute, normalized path.")
    try:
        current = Path(root.anchor)
        for part in root.parts[1:]:
            current = current / part
            current.lstat()
            if current.is_symlink() or not current.is_dir():
                raise IntegrationLaunchError("Integration package root cannot contain symlinks or non-directory components.")
        resolved_root = root.resolve(strict=True)
        dependency = resolved_root / ".bvrplugin-runtime" / "dependencies"
        for candidate in (
            resolved_root / ".bvrplugin-runtime",
            dependency,
        ):
            candidate.lstat()
            if candidate.is_symlink() or not candidate.is_dir():
                raise IntegrationLaunchError("Prepared Integration dependency directory is unavailable or unsafe.")
        script = resolved_root.joinpath(*relative.parts)
        current = resolved_root
        for part in relative.parts:
            current = current / part
            current.lstat()
            if current.is_symlink():
                raise IntegrationLaunchError("Integration entrypoint cannot contain symlinks.")
        if not script.is_file():
            raise IntegrationLaunchError("Integration entrypoint is not a regular file.")
    except IntegrationLaunchError:
        raise
    except OSError as exc:
        raise IntegrationLaunchError("Integration package entrypoint or prepared dependencies are unavailable.") from exc

    return IntegrationLaunchSpec(
        executable=executable,
        argv=(str(script), *arguments),
        cwd=str(resolved_root),
        package_root=str(resolved_root),
        dependency_root=str(dependency),
    )




__all__ = [
    "IntegrationLaunchError",
    "IntegrationLaunchSpec",
    "resolve_integration_launch_spec",
]
