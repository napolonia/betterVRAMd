"""Safe resolution of declarative plugin runtime entrypoints.

This module produces an application-controlled launch specification only. It
never starts a process, imports plugin code, or chooses an interpreter supplied
by the package.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path, PurePosixPath
import stat

from .validation import ManifestValidationError, validate_manifest


class PluginRuntimeError(ValueError):
    """A plugin runtime declaration cannot be resolved safely."""


@dataclass(frozen=True, slots=True)
class PluginLaunchSpec:
    """Resolved, application-owned command specification for a Python plugin."""

    executable: str
    argv: tuple[str, ...]
    cwd: str
    entrypoint: str


def resolve_plugin_launch_spec(
    manifest: object,
    *,
    install_dir: str | os.PathLike[str],
    python_executable: str | os.PathLike[str],
) -> PluginLaunchSpec:
    """Resolve a package-relative Python script using a trusted interpreter path.

    The interpreter is supplied by the application, never by plugin metadata.
    Every entrypoint path component is checked with lstat so symlink substitution
    cannot redirect the script outside the installed package.
    """
    try:
        normalized = validate_manifest(manifest)
    except ManifestValidationError as exc:
        raise PluginRuntimeError(f"Plugin manifest is invalid: {exc}") from exc

    runtime = normalized.get("runtime")
    if runtime is None:
        raise PluginRuntimeError("Plugin does not declare an executable runtime.")

    try:
        root_input = Path(install_dir)
        if not root_input.is_absolute():
            raise PluginRuntimeError("Plugin installation directory must be absolute.")
        root_info = root_input.lstat()
        if stat.S_ISLNK(root_info.st_mode) or not stat.S_ISDIR(root_info.st_mode):
            raise PluginRuntimeError("Plugin installation directory must be a real directory.")
        root = root_input.resolve(strict=True)

        interpreter_input = Path(python_executable)
        if not interpreter_input.is_absolute():
            raise PluginRuntimeError("Application Python interpreter path must be absolute.")
        if ".." in interpreter_input.parts:
            raise PluginRuntimeError("Application Python interpreter path cannot contain traversal components.")

        # Preserve the application-supplied path. In a virtual environment,
        # bin/python is commonly a symlink to the base interpreter. Executing
        # through that venv path is what lets Python discover pyvenv.cfg and
        # use the application's isolated site-packages. Resolve only to verify
        # the actual executable target, not to replace the launch path.
        current = Path(interpreter_input.anchor)
        for part in interpreter_input.parts[1:-1]:
            current = current / part
            info = current.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                raise PluginRuntimeError(
                    "Application Python interpreter parent path must contain only real directories."
                )
        interpreter_target = interpreter_input.resolve(strict=True)
        interpreter_info = interpreter_target.stat()
        if not stat.S_ISREG(interpreter_info.st_mode) or not os.access(interpreter_target, os.X_OK):
            raise PluginRuntimeError("Application Python interpreter is not an executable file.")
        if not (stat.S_ISREG(interpreter_input.lstat().st_mode) or interpreter_input.is_symlink()):
            raise PluginRuntimeError("Application Python interpreter path is not a regular executable.")

        relative = PurePosixPath(runtime["entrypoint"])
        if relative.is_absolute() or any(part in ("", ".", "..") for part in relative.parts):
            raise PluginRuntimeError("Plugin entrypoint path is not a safe relative path.")

        current = root
        for index, part in enumerate(relative.parts):
            current = current / part
            info = current.lstat()
            if stat.S_ISLNK(info.st_mode):
                raise PluginRuntimeError("Plugin entrypoint path must not contain symbolic links.")
            if index < len(relative.parts) - 1 and not stat.S_ISDIR(info.st_mode):
                raise PluginRuntimeError("Plugin entrypoint parent path is not a directory.")
            if index == len(relative.parts) - 1 and not stat.S_ISREG(info.st_mode):
                raise PluginRuntimeError("Plugin entrypoint must be a regular file.")
        entrypoint = current.resolve(strict=True)
        entrypoint.relative_to(root)
    except PluginRuntimeError:
        raise
    except (OSError, ValueError, TypeError) as exc:
        raise PluginRuntimeError(f"Could not safely resolve plugin runtime: {exc}") from exc

    return PluginLaunchSpec(
        executable=str(interpreter_input),
        argv=(str(interpreter_input), "-I", "-B", str(entrypoint)),
        cwd=str(root),
        entrypoint=str(entrypoint),
    )


__all__ = ["PluginLaunchSpec", "PluginRuntimeError", "resolve_plugin_launch_spec"]
