"""Manager-owned provider-isolated Python environment lifecycle primitives.

This module stages CPython 3.14 environments, installs validated wheel sets,
publishes them atomically, and resolves published environments read-only.
"""
from __future__ import annotations

from dataclasses import dataclass
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
from typing import Any, Callable

from .installation_manager_state import default_installation_manager_state_path
from .python_lockfile import (
    PYPI_INDEX_URL,
    PythonLockfileError,
    ValidatedPythonLockfile,
    validate_python_lockfile,
)


_SUPPORTED_VERSION = (3, 14)
_SUPPORTED_PLATFORM = "linux-x86_64"
_ENVIRONMENT_MARKER = ".bvr-provider-environment.json"
_MAX_MARKER_BYTES = 4096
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
_EXPECTED_ENVIRONMENT_PATHS_SCRIPT = (
    "import json, sys, sysconfig; "
    "prefix = sys.argv[1]; "
    "paths = sysconfig.get_paths(scheme='posix_prefix', vars={'base': prefix, 'platbase': prefix, "
    "'installed_base': prefix, 'installed_platbase': prefix, "
    "'prefix': prefix, 'exec_prefix': prefix}); "
    "print(json.dumps({'purelib': paths['purelib'], 'platlib': paths['platlib']}))"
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


@dataclass(frozen=True, slots=True)
class PublishedPythonEnvironment:
    provider_installation_id: str
    operation_id: str
    location_id: str
    provider_version: str
    path: Path
    lock_digest: str


@dataclass(frozen=True, slots=True)
class ResolvedPythonProviderEnvironment:
    """A published provider environment verified against a committed manager record."""

    provider_installation_id: str
    location_id: str
    provider_version: str
    operation_id: str
    lock_digest: str
    path: Path
    python_executable: Path
    purelib: Path
    platlib: Path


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
        purelib = Path(paths["purelib"])
        platlib = Path(paths["platlib"])
        stage_real = stage.resolve(strict=True)
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise PythonProviderEnvironmentError("environment_paths_invalid", "The staged environment returned invalid library paths.") from exc
    if prefix != stage_real:
        raise PythonProviderEnvironmentError("environment_paths_invalid", "The staged interpreter prefix does not match its staging directory.")
    for label, library in (("purelib", purelib), ("platlib", platlib)):
        if not library.is_absolute() or not library.is_relative_to(stage_real) or not library.is_dir():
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
        on_staging_created: Callable[[Path, tuple[int, int, int]], None] | None = None,
        progress_callback: Callable[[str], None] | None = None,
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
        if on_staging_created is not None and not callable(on_staging_created):
            raise PythonProviderEnvironmentError("invalid_staging_callback", "staging identity callback must be callable.")
        if callable(progress_callback):
            progress_callback("Checking the Python interpreter for provider provisioning…")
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
            if on_staging_created is not None:
                stage_info = stage.lstat()
                if stat.S_ISLNK(stage_info.st_mode) or not stat.S_ISDIR(stage_info.st_mode):
                    raise PythonProviderEnvironmentError("unsafe_directory", "The new provider staging path is not a real directory.")
                on_staging_created(
                    stage,
                    (stage_info.st_dev, stage_info.st_ino, stat.S_IFMT(stage_info.st_mode)),
                )
            if callable(progress_callback):
                progress_callback("Creating the isolated Python environment…")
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
            if callable(progress_callback):
                progress_callback("Verifying the isolated Python environment…")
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


    def publish(self, staged: StagedPythonEnvironment, *, provider_version: str) -> PublishedPythonEnvironment:
        """Atomically publish a complete staged environment with an ownership marker."""
        if not isinstance(staged, StagedPythonEnvironment):
            raise PythonProviderEnvironmentError("invalid_staging", "A staged provider environment is required.")
        if not isinstance(provider_version, str) or not provider_version or len(provider_version) > 128 or any(ord(ch) < 33 for ch in provider_version):
            raise PythonProviderEnvironmentError("invalid_provider_version", "Provider version must be a bounded non-empty string.")
        expected_stage = self.root / ".staging" / f"{staged.operation_id}--{staged.provider_installation_id}"
        if staged.path != expected_stage:
            raise PythonProviderEnvironmentError("staging_identity_mismatch", "The staging path does not match its manager-owned identity.")
        _check_directory(self.root, allow_missing=False)
        _check_directory(staged.path.parent, allow_missing=False)
        _check_directory(staged.path, allow_missing=False)
        for library in (staged.purelib, staged.platlib):
            if not library.is_relative_to(staged.path) or not _check_directory(library, allow_missing=False):
                raise PythonProviderEnvironmentError("staging_invalid", "A staged library directory is outside the environment.")
        _reject_unsafe_tree(staged.path, trusted_interpreter=self.interpreter)
        lock_payload = {
            "lock_version": staged.lockfile.lock_version,
            "source": staged.lockfile.source,
            "artifacts": [
                {"name": item.name, "version": item.version, "filename": item.filename,
                 "sha256": item.sha256, "requires_python": item.requires_python, "tags": list(item.tags)}
                for item in staged.lockfile.artifacts
            ],
        }
        lock_digest = hashlib.sha256(json.dumps(lock_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
        marker = {
            "schema": 1,
            "provider_installation_id": staged.provider_installation_id,
            "operation_id": staged.operation_id,
            "location_id": staged.location_id,
            "provider_version": provider_version,
            "lock_digest": lock_digest,
        }
        marker_bytes = json.dumps(marker, sort_keys=True, separators=(",", ":")).encode("utf-8")
        if len(marker_bytes) > _MAX_MARKER_BYTES:
            raise PythonProviderEnvironmentError("marker_too_large", "Provider ownership metadata exceeds its size limit.")
        marker_path = staged.path / _ENVIRONMENT_MARKER
        try:
            descriptor = os.open(marker_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(descriptor, "wb") as target_file:
                target_file.write(marker_bytes)
                target_file.flush()
                os.fsync(target_file.fileno())
        except FileExistsError as exc:
            raise PythonProviderEnvironmentError("marker_exists", "The staged environment already contains ownership metadata.") from exc
        except OSError as exc:
            raise PythonProviderEnvironmentError("marker_write_failed", "Provider ownership metadata could not be written.") from exc

        target = self.environment_path_for(staged.location_id)
        providers_root = self.root / "providers"
        try:
            relative_parent = target.parent.relative_to(providers_root)
        except ValueError as exc:
            raise PythonProviderEnvironmentError("target_invalid", "The provider target is outside the manager root.") from exc
        current = providers_root
        _check_directory(current, allow_missing=False)
        for part in relative_parent.parts:
            current = current / part
            _check_directory(current, allow_missing=False)
        if target.exists() or target.is_symlink():
            raise PythonProviderEnvironmentError("target_exists", "The provider environment target already exists.")
        _rename_directory_noreplace(staged.path, target)
        published = PublishedPythonEnvironment(
            provider_installation_id=staged.provider_installation_id,
            operation_id=staged.operation_id,
            location_id=staged.location_id,
            provider_version=provider_version,
            path=target,
            lock_digest=lock_digest,
        )
        self._verify_published_marker(published)
        return published

    def resolve_published(
        self,
        provider_installation: dict[str, Any],
    ) -> ResolvedPythonProviderEnvironment:
        """Verify and resolve a published Python environment from a committed provider record."""
        if not isinstance(provider_installation, dict):
            raise PythonProviderEnvironmentError("invalid_provider_record", "A committed provider installation record is required.")
        installation = _require_identity(provider_installation.get("installation_id"), "installation_id")
        location = _require_location_id(provider_installation.get("location_id"))
        version = provider_installation.get("provider_version")
        provisioning = provider_installation.get("provisioning")
        if (
            provider_installation.get("kind") != "python-runtime"
            or provider_installation.get("scope") != "provider-isolated"
            or provider_installation.get("verification_status") != "verified"
            or provider_installation.get("lifecycle_state") != "installed"
            or not isinstance(provisioning, dict)
            or provisioning.get("strategy") != "python-wheel-set"
            or not isinstance(provisioning.get("lockfile"), str)
            or not provisioning["lockfile"]
            or not isinstance(version, str)
            or not version
            or len(version) > 128
            or any(ord(char) < 33 for char in version)
        ):
            raise PythonProviderEnvironmentError("invalid_provider_record", "The provider record is not a supported isolated Python runtime.")

        _validate_interpreter(self.interpreter)
        target = self.environment_path_for(location)
        _check_directory_chain(self.root)
        providers_root = self.root / "providers"
        _check_directory(providers_root, allow_missing=False)
        try:
            relative_parent = target.parent.relative_to(providers_root)
        except ValueError as exc:
            raise PythonProviderEnvironmentError("published_identity_mismatch", "The provider environment parent is outside the manager-owned root.") from exc
        current = providers_root
        for part in relative_parent.parts:
            current = current / part
            _check_directory(current, allow_missing=False)
        _check_directory(target, allow_missing=False)
        _reject_unsafe_tree(target, trusted_interpreter=self.interpreter)

        marker_path = target / _ENVIRONMENT_MARKER
        marker_bytes = _read_bounded_regular_file(marker_path, _MAX_MARKER_BYTES, "marker_invalid")
        try:
            marker = json.loads(marker_bytes.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise PythonProviderEnvironmentError("marker_invalid", "Provider ownership metadata is not valid UTF-8 JSON.") from exc
        if not isinstance(marker, dict) or set(marker) != {
            "schema", "provider_installation_id", "operation_id",
            "location_id", "provider_version", "lock_digest",
        }:
            raise PythonProviderEnvironmentError("marker_invalid", "Provider ownership metadata has an invalid shape.")
        if (
            type(marker.get("schema")) is not int
            or marker["schema"] != 1
            or marker.get("provider_installation_id") != installation
            or marker.get("location_id") != location
            or marker.get("provider_version") != version
        ):
            raise PythonProviderEnvironmentError("ownership_mismatch", "Provider ownership metadata does not match the committed installation.")
        operation = marker.get("operation_id")
        digest = marker.get("lock_digest")
        if not isinstance(operation, str) or not _ID.fullmatch(operation):
            raise PythonProviderEnvironmentError("marker_invalid", "Provider publication operation identity is invalid.")
        if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise PythonProviderEnvironmentError("marker_invalid", "Provider lock digest is invalid.")

        executable = target / "bin" / "python"
        try:
            executable_info = executable.lstat()
            executable_target = executable.resolve(strict=True)
        except OSError as exc:
            raise PythonProviderEnvironmentError("environment_incomplete", "The published provider environment has no trusted Python executable.") from exc
        if (
            not stat.S_ISLNK(executable_info.st_mode)
            or _is_reparse_point(executable_info)
            or executable_target != self.interpreter
        ):
            raise PythonProviderEnvironmentError("untrusted_environment_interpreter", "The provider environment Python executable does not resolve to the trusted application interpreter.")

        config_path = target / "pyvenv.cfg"
        config_bytes = _read_bounded_regular_file(config_path, 16 * 1024, "environment_incomplete")
        try:
            config_text = config_bytes.decode("utf-8")
        except UnicodeError as exc:
            raise PythonProviderEnvironmentError("environment_incomplete", "The provider environment configuration is not valid UTF-8.") from exc
        settings = {
            line.split("=", 1)[0].strip().lower(): line.split("=", 1)[1].strip().lower()
            for line in config_text.splitlines()
            if "=" in line
        }
        if settings.get("include-system-site-packages") != "false":
            raise PythonProviderEnvironmentError("environment_not_isolated", "The provider environment enables system site-packages.")
        home = settings.get("home")
        try:
            home_path = Path(home).resolve(strict=True) if home else None
        except OSError:
            home_path = None
        if home_path != self.interpreter.parent:
            raise PythonProviderEnvironmentError("untrusted_environment_interpreter", "The provider environment base-interpreter location does not match the trusted application runtime.")
        if tuple((target / "bin").glob("pip*")):
            raise PythonProviderEnvironmentError("environment_not_isolated", "The provider environment unexpectedly contains pip.")

        purelib, platlib = _resolve_published_library_paths(target, self.interpreter)
        if (purelib / "pip").exists() or (platlib / "pip").exists():
            raise PythonProviderEnvironmentError("environment_not_isolated", "The provider environment unexpectedly contains pip.")
        return ResolvedPythonProviderEnvironment(
            provider_installation_id=installation,
            location_id=location,
            provider_version=version,
            operation_id=operation,
            lock_digest=digest,
            path=target,
            python_executable=executable,
            purelib=purelib,
            platlib=platlib,
        )

    def rollback_staged(self, staged: StagedPythonEnvironment) -> bool:
        """Remove only the exact staging directory named by its staged identity."""
        if not isinstance(staged, StagedPythonEnvironment):
            raise PythonProviderEnvironmentError("invalid_staging", "A staged provider environment is required.")
        expected = self.root / ".staging" / f"{staged.operation_id}--{staged.provider_installation_id}"
        if staged.path != expected:
            raise PythonProviderEnvironmentError("staging_identity_mismatch", "The staging path does not match its manager-owned identity.")
        _check_directory(staged.path.parent, allow_missing=False)
        if not _check_directory(staged.path, allow_missing=True):
            return False
        _reject_unsafe_tree(staged.path, trusted_interpreter=self.interpreter)
        shutil.rmtree(staged.path)
        return True

    def rollback_published(self, published: PublishedPythonEnvironment) -> bool:
        """Remove a published environment only after its complete marker matches."""
        if not _check_directory(published.path, allow_missing=True):
            return False
        self._verify_published_marker(published)
        _reject_unsafe_tree(published.path, trusted_interpreter=self.interpreter)
        shutil.rmtree(published.path)
        return True

    def _verify_published_marker(self, published: PublishedPythonEnvironment) -> None:
        expected = self.environment_path_for(published.location_id)
        if published.path != expected:
            raise PythonProviderEnvironmentError("published_identity_mismatch", "The published path does not match its manager-owned location.")
        _check_directory(self.root, allow_missing=False)
        providers_root = self.root / "providers"
        _check_directory(providers_root, allow_missing=False)
        try:
            relative_parent = expected.parent.relative_to(providers_root)
        except ValueError as exc:
            raise PythonProviderEnvironmentError("published_identity_mismatch", "The published parent is outside the manager-owned provider root.") from exc
        current = providers_root
        for part in relative_parent.parts:
            current = current / part
            _check_directory(current, allow_missing=False)
        _check_directory(published.path, allow_missing=False)
        marker_path = published.path / _ENVIRONMENT_MARKER
        try:
            info = marker_path.lstat()
            if stat.S_ISLNK(info.st_mode) or _is_reparse_point(info) or not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_MARKER_BYTES:
                raise PythonProviderEnvironmentError("marker_invalid", "Provider ownership metadata is not a bounded regular file.")
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
        except PythonProviderEnvironmentError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise PythonProviderEnvironmentError("marker_invalid", "Provider ownership metadata could not be read.") from exc
        expected_marker = {
            "schema": 1,
            "provider_installation_id": published.provider_installation_id,
            "operation_id": published.operation_id,
            "location_id": published.location_id,
            "provider_version": published.provider_version,
            "lock_digest": published.lock_digest,
        }
        if marker != expected_marker:
            raise PythonProviderEnvironmentError("ownership_mismatch", "Provider ownership metadata does not match the requested operation.")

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



def _resolve_published_library_paths(
    environment: Path,
    trusted_interpreter: Path,
) -> tuple[Path, Path]:
    """Derive venv library paths using only the trusted application interpreter."""
    try:
        environment_real = environment.resolve(strict=True)
    except OSError as exc:
        raise PythonProviderEnvironmentError("environment_paths_invalid", "The published provider environment path is unavailable.") from exc
    paths = _run_json(
        trusted_interpreter,
        _EXPECTED_ENVIRONMENT_PATHS_SCRIPT,
        str(environment_real),
    )
    try:
        purelib = Path(paths["purelib"])
        platlib = Path(paths["platlib"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PythonProviderEnvironmentError("environment_paths_invalid", "The trusted interpreter returned invalid provider library paths.") from exc
    for label, library in (("purelib", purelib), ("platlib", platlib)):
        if not library.is_absolute() or not library.is_relative_to(environment_real):
            raise PythonProviderEnvironmentError("environment_paths_invalid", f"The published {label} path is outside the provider environment.")
        current = environment_real
        for part in library.relative_to(environment_real).parts:
            current = current / part
            _check_directory(current, allow_missing=False)
    return purelib, platlib


def _check_directory_chain(path: Path) -> None:
    absolute = path.expanduser().absolute()
    current = Path(absolute.anchor)
    _check_directory(current, allow_missing=False)
    for part in absolute.parts[1:]:
        current = current / part
        _check_directory(current, allow_missing=False)


def _read_bounded_regular_file(path: Path, maximum: int, error_code: str) -> bytes:
    descriptor = -1
    try:
        descriptor = os.open(
            path,
            os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0),
        )
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or _is_reparse_point(info) or info.st_size > maximum:
            raise PythonProviderEnvironmentError(error_code, "A provider environment metadata file is not a bounded regular file.")
        with os.fdopen(descriptor, "rb") as source:
            descriptor = -1
            payload = source.read(maximum + 1)
        if len(payload) > maximum:
            raise PythonProviderEnvironmentError(error_code, "A provider environment metadata file exceeds its size limit.")
        return payload
    except PythonProviderEnvironmentError:
        raise
    except OSError as exc:
        raise PythonProviderEnvironmentError(error_code, "A provider environment metadata file could not be read safely.") from exc
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _rename_directory_noreplace(source: Path, target: Path) -> None:
    """Use Linux renameat2(RENAME_NOREPLACE) to prevent target replacement."""
    if os.name != "posix":
        raise PythonProviderEnvironmentError("unsupported_platform", "Atomic provider publication currently requires Linux.")
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        renameat2 = libc.renameat2
    except (OSError, AttributeError) as exc:
        raise PythonProviderEnvironmentError("atomic_publish_unavailable", "Atomic no-replace directory publication is unavailable.") from exc
    renameat2.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    renameat2.restype = ctypes.c_int
    if renameat2(-100, os.fsencode(source), -100, os.fsencode(target), 1) != 0:
        error = ctypes.get_errno()
        code = "target_exists" if error == errno.EEXIST else "publish_failed"
        raise PythonProviderEnvironmentError(code, "The staged provider environment could not be atomically published.")


def _reject_unsafe_tree(root: Path, *, trusted_interpreter: Path) -> None:
    """Reject symlinks, reparse points, and special files before owned cleanup."""
    for directory, names, files in os.walk(root, topdown=True, followlinks=False):
        base = Path(directory)
        for name in (*names, *files):
            path = base / name
            try:
                info = path.lstat()
            except OSError as exc:
                raise PythonProviderEnvironmentError("unsafe_environment_tree", "The provider environment changed during ownership verification.") from exc
            if stat.S_ISLNK(info.st_mode):
                # CPython's venv builder creates interpreter links in bin and,
                # on some Linux layouts, a root-level lib64 -> lib alias.
                # Permit only these exact standard-library-owned links.
                if path.parent == root / "bin":
                    try:
                        # venv may create additional interpreter aliases (including
                        # platform-specific Unicode aliases). They are safe only
                        # when they resolve all the way to the trusted base binary.
                        if path.resolve(strict=True) == trusted_interpreter:
                            continue
                    except OSError:
                        pass
                if path == root / "lib64":
                    try:
                        if path.resolve(strict=True) == root / "lib":
                            continue
                    except OSError:
                        pass
                raise PythonProviderEnvironmentError("unsafe_environment_tree", "The provider environment contains an unsafe symlink.")
            if _is_reparse_point(info) or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                raise PythonProviderEnvironmentError("unsafe_environment_tree", "The provider environment contains an unsafe filesystem entry.")


__all__ = [
    "PythonProviderEnvironmentError",
    "StagedPythonEnvironment",
    "PublishedPythonEnvironment",
    "ResolvedPythonProviderEnvironment",
    "PythonProviderEnvironmentManager",
    "default_python_provider_environment_root",
]
