"""Staging primitives for manager-owned, provider-isolated Python environments.

This module creates an empty CPython 3.14 virtual environment. Wheel
installation and publication are deliberately handled by later checkpoints.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
from typing import Any

from .installation_manager_state import default_installation_manager_state_path
from .python_lockfile import (
    PYPI_INDEX_URL,
    PythonLockfileError,
    ValidatedPythonLockfile,
    validate_python_lockfile,
)


_SUPPORTED_VERSION = (3, 14)
_SUPPORTED_PLATFORM = "linux-x86_64"
_ID = re.compile(r"^[a-z][a-z0-9_-]{2,127}$")
_LOCATION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,191}$")
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_METADATA_SCRIPT = (
    "import json, platform, sys, sysconfig; "
    "print(json.dumps({'implementation': sys.implementation.name, "
    "'version': list(sys.version_info[:3]), 'platform': sysconfig.get_platform(), "
    "'machine': platform.machine()}))"
)
_ENVIRONMENT_PATH_SCRIPT = (
    "import json, sys, sysconfig; "
    "print(json.dumps({'prefix': sys.prefix, "
    "'purelib': sysconfig.get_path('purelib'), "
    "'platlib': sysconfig.get_path('platlib')}))"
)
_CREATE_ENVIRONMENT_SCRIPT = (
    "import sys, venv; "
    "venv.EnvBuilder(with_pip=False, system_site_packages=False, "
    "clear=False, symlinks=True).create(sys.argv[1])"
)


class PythonProviderEnvironmentError(ValueError):
    """A provider-isolated Python environment could not be staged."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class StagedPythonEnvironment:
    """An empty, isolated environment created beneath the manager staging root."""

    provider_installation_id: str
    operation_id: str
    location_id: str
    path: Path
    python_executable: Path
    purelib: Path
    platlib: Path
    lockfile: ValidatedPythonLockfile


def default_python_provider_environment_root() -> Path:
    """Return the manager-owned provider environment root."""
    return default_installation_manager_state_path().parent / "provider-environments"


def _is_reparse_point(info: os.stat_result) -> bool:
    return bool(getattr(info, "st_file_attributes", 0) & _REPARSE_POINT)


def _require_identity(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise PythonProviderEnvironmentError("invalid_identity", f"{field} is not a valid manager identity.")
    return value


def _require_location_id(value: Any) -> str:
    if not isinstance(value, str) or not _LOCATION_ID.fullmatch(value):
        raise PythonProviderEnvironmentError("invalid_location_id", "location_id is not a safe relative identity.")
    parts = value.split("/")
    if value.startswith("/") or any(part in {"", ".", ".."} for part in parts) or "\\" in value:
        raise PythonProviderEnvironmentError("invalid_location_id", "location_id must be a safe relative identity.")
    return value


def _check_directory(path: Path, *, allow_missing: bool) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        if allow_missing:
            return False
        raise PythonProviderEnvironmentError("directory_missing", "A required manager directory is missing.")
    except OSError as exc:
        raise PythonProviderEnvironmentError("directory_unavailable", "A manager directory could not be inspected.") from exc
    if stat.S_ISLNK(info.st_mode) or _is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
        raise PythonProviderEnvironmentError("unsafe_directory", "A manager path contains a symlink, reparse point, or non-directory.")
    return True


def _ensure_private_directory_tree(path: Path) -> Path:
    absolute = path.expanduser().absolute()
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        if not _check_directory(current, allow_missing=True):
            try:
                current.mkdir(mode=0o700)
            except FileExistsError:
                pass
            except OSError as exc:
                raise PythonProviderEnvironmentError("directory_create_failed", "A manager directory could not be created.") from exc
            _check_directory(current, allow_missing=False)
    if os.name == "posix":
        try:
            os.chmod(absolute, 0o700)
        except OSError as exc:
            raise PythonProviderEnvironmentError("directory_permissions_failed", "The manager directory could not be secured.") from exc
    return absolute


def _validate_lockfile(lockfile: ValidatedPythonLockfile) -> ValidatedPythonLockfile:
    if not isinstance(lockfile, ValidatedPythonLockfile):
        raise PythonProviderEnvironmentError("invalid_lockfile", "A validated Python lockfile is required.")
    try:
        normalized = validate_python_lockfile({
            "lock_version": lockfile.lock_version,
            "source": lockfile.source,
            "artifacts": [{
                "kind": "python-wheel",
                "name": item.name,
                "version": item.version,
                "filename": item.filename,
                "sha256": item.sha256,
                "requires_python": item.requires_python,
                "tags": list(item.tags),
            } for item in lockfile.artifacts],
        })
    except (PythonLockfileError, TypeError, ValueError, AttributeError) as exc:
        raise PythonProviderEnvironmentError("invalid_lockfile", "The provider lockfile is not valid for this runtime.") from exc
    if normalized != lockfile or lockfile.source != PYPI_INDEX_URL:
        raise PythonProviderEnvironmentError("invalid_lockfile", "The provider lockfile is not in normalized canonical form.")
    return normalized


def _run_json(interpreter: Path, script: str, *arguments: str) -> dict[str, Any]:
    try:
        completed = subprocess.run(
            [str(interpreter), "-I", "-S", "-c", script, *arguments],
            check=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="strict",
            timeout=30,
        )
        value = json.loads(completed.stdout)
    except (OSError, subprocess.SubprocessError, UnicodeError, json.JSONDecodeError) as exc:
        raise PythonProviderEnvironmentError("interpreter_probe_failed", "The trusted Python interpreter could not be inspected.") from exc
    if not isinstance(value, dict):
        raise PythonProviderEnvironmentError("interpreter_probe_failed", "The Python interpreter returned invalid metadata.")
    return value


def _trusted_interpreter_path(value: str | os.PathLike[str]) -> Path:
    try:
        requested = Path(value).expanduser()
        resolved = requested.resolve(strict=True)
        info = resolved.stat()
    except (OSError, TypeError, ValueError) as exc:
        raise PythonProviderEnvironmentError("interpreter_unavailable", "The trusted application Python interpreter is unavailable.") from exc
    if not stat.S_ISREG(info.st_mode) or _is_reparse_point(info) or not os.access(resolved, os.X_OK):
        raise PythonProviderEnvironmentError("interpreter_unavailable", "The trusted application Python interpreter must be an executable regular file.")
    return resolved


def _validate_interpreter(interpreter: Path) -> dict[str, Any]:
    if os.name != "posix":
        raise PythonProviderEnvironmentError("unsupported_platform", "Provider environments currently require Linux.")
    metadata = _run_json(interpreter, _METADATA_SCRIPT)
    if (
        metadata.get("implementation") != "cpython"
        or not isinstance(metadata.get("version"), list)
        or tuple(metadata["version"][:2]) != _SUPPORTED_VERSION
        or metadata.get("platform") != _SUPPORTED_PLATFORM
        or metadata.get("machine") not in {"x86_64", "AMD64"}
    ):
        raise PythonProviderEnvironmentError(
            "unsupported_interpreter",
            "Provider environments require CPython 3.14 on Linux x86_64.",
        )
    return metadata


def _validate_environment_paths(stage: Path, interpreter: Path) -> tuple[Path, Path, Path]:
    executable = stage / "bin" / "python"
    try:
        executable_info = executable.lstat()
    except OSError as exc:
        raise PythonProviderEnvironmentError("environment_incomplete", "The staged environment has no Python executable.") from exc
    if not (stat.S_ISREG(executable_info.st_mode) or stat.S_ISLNK(executable_info.st_mode)):
        raise PythonProviderEnvironmentError("environment_incomplete", "The staged Python executable is not a regular file or interpreter symlink.")
    if not os.access(executable, os.X_OK):
        raise PythonProviderEnvironmentError("environment_incomplete", "The staged Python executable is not executable.")

    paths = _run_json(executable, _ENVIRONMENT_PATH_SCRIPT)
    try:
        prefix = Path(paths["prefix"]).resolve(strict=True)
        purelib = Path(paths["purelib"]).resolve(strict=True)
        platlib = Path(paths["platlib"]).resolve(strict=True)
        stage_real = stage.resolve(strict=True)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise PythonProviderEnvironmentError("environment_paths_invalid", "The staged environment returned invalid library paths.") from exc
    if prefix != stage_real:
        raise PythonProviderEnvironmentError("environment_paths_invalid", "The staged interpreter prefix does not match its staging directory.")
    for label, library in (("purelib", purelib), ("platlib", platlib)):
        if not library.is_relative_to(stage_real) or not library.is_dir():
            raise PythonProviderEnvironmentError("environment_paths_invalid", f"The staged {label} directory is outside the environment.")
        current = stage_real
        for part in library.relative_to(stage_real).parts:
            current = current / part
            _check_directory(current, allow_missing=False)
    return executable, purelib, platlib


class PythonProviderEnvironmentManager:
    """Create empty provider-isolated environments without installing packages."""

    def __init__(
        self,
        root: str | os.PathLike[str] | None = None,
        *,
        interpreter: str | os.PathLike[str],
    ) -> None:
        self.root = Path(root if root is not None else default_python_provider_environment_root()).expanduser().absolute()
        self.interpreter = _trusted_interpreter_path(interpreter)

    def environment_path_for(self, location_id: str) -> Path:
        """Map a validated manager location identity beneath the provider root."""
        identity = _require_location_id(location_id)
        return self.root / "providers" / Path(*identity.split("/"))

    def stage(
        self,
        *,
        provider_installation_id: str,
        operation_id: str,
        location_id: str,
        lockfile: ValidatedPythonLockfile,
    ) -> StagedPythonEnvironment:
        """Create a fresh, empty venv for one provider installation.

        This checkpoint only stages the interpreter environment. It does not
        acquire or install the lockfile's wheel artifacts and does not publish
        the environment to its final provider location.
        """
        installation = _require_identity(provider_installation_id, "provider_installation_id")
        operation = _require_identity(operation_id, "operation_id")
        location = _require_location_id(location_id)
        normalized_lock = _validate_lockfile(lockfile)
        _validate_interpreter(self.interpreter)

        root = _ensure_private_directory_tree(self.root)
        staging_root = _ensure_private_directory_tree(root / ".staging")
        providers_root = _ensure_private_directory_tree(root / "providers")
        # Ensure the eventual target's parent is safe now; do not create the target.
        target = self.environment_path_for(location)
        target_parent = target.parent
        relative_parent = target_parent.relative_to(providers_root) if target_parent != providers_root else Path()
        current = providers_root
        for part in relative_parent.parts:
            current = current / part
            if not _check_directory(current, allow_missing=True):
                try:
                    current.mkdir(mode=0o700)
                except FileExistsError:
                    pass
                except OSError as exc:
                    raise PythonProviderEnvironmentError("directory_create_failed", "The provider target parent could not be created.") from exc
                _check_directory(current, allow_missing=False)

        stage_name = f"{operation}--{installation}"
        stage = staging_root / stage_name
        if _check_directory(stage, allow_missing=True):
            raise PythonProviderEnvironmentError("staging_exists", "A staging environment already exists for this operation.")
        try:
            stage.mkdir(mode=0o700)
        except FileExistsError as exc:
            raise PythonProviderEnvironmentError("staging_exists", "A staging environment already exists for this operation.") from exc
        except OSError as exc:
            raise PythonProviderEnvironmentError("staging_create_failed", "The provider environment staging directory could not be created.") from exc

        try:
            completed = subprocess.run(
                [str(self.interpreter), "-I", "-S", "-c", _CREATE_ENVIRONMENT_SCRIPT, str(stage)],
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="strict",
                timeout=120,
            )
            if completed.returncode != 0:
                raise PythonProviderEnvironmentError("environment_create_failed", "The standard-library venv builder failed.")
            executable, purelib, platlib = _validate_environment_paths(stage, self.interpreter)
            config = stage / "pyvenv.cfg"
            try:
                config_info = config.lstat()
                config_text = config.read_text(encoding="utf-8")
            except OSError as exc:
                raise PythonProviderEnvironmentError("environment_incomplete", "The staged environment configuration is missing.") from exc
            if stat.S_ISLNK(config_info.st_mode) or not stat.S_ISREG(config_info.st_mode):
                raise PythonProviderEnvironmentError("environment_incomplete", "The staged environment configuration is not a regular file.")
            settings = {
                line.split("=", 1)[0].strip().lower(): line.split("=", 1)[1].strip().lower()
                for line in config_text.splitlines()
                if "=" in line
            }
            pip_scripts = tuple((stage / "bin").glob("pip*"))
            pip_package = purelib / "pip"
            if settings.get("include-system-site-packages") != "false" or pip_scripts or pip_package.exists():
                raise PythonProviderEnvironmentError("environment_not_isolated", "The staged environment enabled system packages or contains pip.")
            return StagedPythonEnvironment(
                provider_installation_id=installation,
                operation_id=operation,
                location_id=location,
                path=stage,
                python_executable=executable,
                purelib=purelib,
                platlib=platlib,
                lockfile=normalized_lock,
            )
        except PythonProviderEnvironmentError:
            self._remove_owned_stage(stage, staging_root)
            raise
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            self._remove_owned_stage(stage, staging_root)
            raise PythonProviderEnvironmentError("environment_create_failed", "The provider-isolated Python environment could not be created.") from exc
        except BaseException:
            self._remove_owned_stage(stage, staging_root)
            raise

    @staticmethod
    def _remove_owned_stage(stage: Path, staging_root: Path) -> None:
        try:
            if stage.parent != staging_root or not _check_directory(stage, allow_missing=True):
                return
            shutil.rmtree(stage)
        except (OSError, PythonProviderEnvironmentError):
            # Preserve the original provisioning error. A later manager recovery
            # pass can inspect any remaining operation-owned staging directory.
            pass


__all__ = [
    "PythonProviderEnvironmentError",
    "StagedPythonEnvironment",
    "PythonProviderEnvironmentManager",
    "default_python_provider_environment_root",
]
