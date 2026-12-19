"""Trusted application-owned launch inputs for a local Integration process."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


class IntegrationLaunchError(ValueError):
    """Invalid trusted Integration launch inputs."""


@dataclass(frozen=True, slots=True)
class IntegrationLaunchSpec:
    """Launch an Integration with exactly one dependency source.

    Legacy specs use the application interpreter and package-local dependencies.
    Provider-backed specs use a manager-verified venv interpreter and its two
    validated library directories. The two modes are mutually exclusive.
    """

    executable: str
    argv: tuple[str, ...]
    cwd: str
    package_root: str
    dependency_root: str | None
    provider_environment_root: str | None = None
    provider_purelib: str | None = None
    provider_platlib: str | None = None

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
        ):
            if not isinstance(value, str) or not Path(value).is_absolute():
                raise IntegrationLaunchError(f"Integration {label} must be an absolute path.")
            if chr(0) in value:
                raise IntegrationLaunchError(f"Integration {label} must be NUL-free.")
        if self.dependency_root is not None and (
            not isinstance(self.dependency_root, str)
            or not Path(self.dependency_root).is_absolute()
            or chr(0) in self.dependency_root
        ):
            raise IntegrationLaunchError("Integration dependency root must be an absolute, NUL-free path.")
        provider_paths = (
            self.provider_environment_root,
            self.provider_purelib,
            self.provider_platlib,
        )
        provider_backed = any(value is not None for value in provider_paths)
        if provider_backed:
            if any(not isinstance(value, str) or not Path(value).is_absolute() or chr(0) in value for value in provider_paths):
                raise IntegrationLaunchError("Provider environment and library paths must be supplied together as absolute paths.")
            if self.dependency_root is not None:
                raise IntegrationLaunchError("Provider-backed launches cannot also select package-local dependencies.")
        elif self.dependency_root is None:
            raise IntegrationLaunchError("Package-backed launches require a dependency root.")


def resolve_integration_launch_spec(
    *,
    executable: str,
    package_root: str | Path,
    runtime: Mapping[str, object],
    arguments: Sequence[str] = (),
    provider_environment_root: str | None = None,
    provider_purelib: str | None = None,
    provider_platlib: str | None = None,
) -> IntegrationLaunchSpec:
    """Resolve a validated component runtime into a package-owned launch spec.

    The manifest selects only a relative Python entrypoint. The application
    supplies the interpreter and arguments. Legacy mode requires the reserved
    package-local dependency directory; provider-backed mode omits it.
    """
    provider_paths = (provider_environment_root, provider_purelib, provider_platlib)
    provider_backed = any(value is not None for value in provider_paths)
    if provider_backed and any(
        not isinstance(value, str) or not Path(value).is_absolute() or chr(0) in value
        for value in provider_paths
    ):
        raise IntegrationLaunchError("Provider environment and library paths must be supplied together as absolute paths.")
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
        if provider_backed:
            dependency = None
        else:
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
        dependency_root=None if dependency is None else str(dependency),
        provider_environment_root=provider_environment_root,
        provider_purelib=provider_purelib,
        provider_platlib=provider_platlib,
    )



def resolve_provider_backed_integration_launch_spec(
    *,
    provider_environment: object,
    package_root: str | Path,
    runtime: Mapping[str, object],
    arguments: Sequence[str] = (),
) -> IntegrationLaunchSpec:
    """Resolve an Integration entrypoint against one verified provider environment."""
    required = ("path", "python_executable", "purelib", "platlib")
    if any(not isinstance(getattr(provider_environment, name, None), Path) for name in required):
        raise IntegrationLaunchError("A verified Python provider environment is required.")
    return resolve_integration_launch_spec(
        executable=str(provider_environment.python_executable),
        package_root=package_root,
        runtime=runtime,
        arguments=arguments,
        provider_environment_root=str(provider_environment.path),
        provider_purelib=str(provider_environment.purelib),
        provider_platlib=str(provider_environment.platlib),
    )


__all__ = [
    "IntegrationLaunchError",
    "IntegrationLaunchSpec",
    "resolve_integration_launch_spec",
    "resolve_provider_backed_integration_launch_spec",
]
