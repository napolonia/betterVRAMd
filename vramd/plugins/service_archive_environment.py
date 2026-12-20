"""Managed source-archive locations for Toolbox-provisioned Services.

The Installation Manager owns acquisition, staging and publication. Service
runtime code only resolves an already-published provider from committed state.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
from typing import Any, Callable

from .installation_manager_state import default_installation_manager_state_path
from .service_archive_download import (
    MaterializedServiceArchive,
    ServiceArchiveError,
    materialize_service_archive,
)

_MARKER = ".bettervramd-service-provider.json"
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}$")


class ServiceArchiveEnvironmentError(ValueError):
    """A managed Service source provider could not be staged or resolved."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class StagedServiceArchive:
    provider_installation_id: str
    provider_id: str
    provider_version: str
    operation_id: str
    location_id: str
    revision: str
    directory_identity: tuple[int, int, int]
    archive: MaterializedServiceArchive


@dataclass(frozen=True, slots=True)
class PublishedServiceArchive:
    provider_installation_id: str
    provider_id: str
    provider_version: str
    operation_id: str
    location_id: str
    revision: str
    directory_identity: tuple[int, int, int]
    path: Path
    sha256: str


def default_service_archive_root() -> Path:
    """Return the Toolbox-owned source archive root."""
    return default_installation_manager_state_path().parent / "service-sources"


def _identity(path: Path) -> tuple[int, int, int]:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise ServiceArchiveEnvironmentError("directory_invalid", "Managed Service source path must be a real directory.")
    return info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)


def _identity_part(value: Any, field: str) -> str:
    if not isinstance(value, str) or _ID.fullmatch(value) is None:
        raise ServiceArchiveEnvironmentError("identity_invalid", f"{field} is not a valid manager identity.")
    return value


def _write_generated_files(root: Path, declarations: Any, *, allow_existing_identical: bool = False) -> None:
    """Materialize hash-pinned files, optionally accepting identical prior output."""
    if declarations is None:
        return
    if not isinstance(declarations, list) or len(declarations) > 32:
        raise ServiceArchiveEnvironmentError("generated_files_invalid", "Generated Service files must be a bounded array.")
    total = 0
    for index, item in enumerate(declarations):
        if not isinstance(item, dict) or set(item) != {"path", "content", "sha256"}:
            raise ServiceArchiveEnvironmentError("generated_file_invalid", f"Generated Service file {index} is invalid.")
        relative, content, digest = item.get("path"), item.get("content"), item.get("sha256")
        if (
            not isinstance(relative, str) or not relative or len(relative) > 1024
            or relative.startswith("/") or "\\" in relative
            or any(part in {"", ".", ".."} or re.fullmatch(r"[A-Za-z0-9_.-]+", part) is None for part in relative.split("/"))
            or relative == _MARKER
        ):
            raise ServiceArchiveEnvironmentError("generated_file_path_invalid", f"Generated Service file {index} has an unsafe path.")
        if not isinstance(content, str) or len(content) > 65536:
            raise ServiceArchiveEnvironmentError("generated_file_content_invalid", f"Generated Service file {index} content is invalid.")
        encoded = content.encode("utf-8")
        total += len(encoded)
        if total > 262144:
            raise ServiceArchiveEnvironmentError("generated_files_too_large", "Generated Service files exceed the combined size limit.")
        if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            raise ServiceArchiveEnvironmentError("generated_file_digest_invalid", f"Generated Service file {index} digest is invalid.")
        if hashlib.sha256(encoded).hexdigest() != digest:
            raise ServiceArchiveEnvironmentError("generated_file_digest_mismatch", f"generated_file_digest_mismatch: Generated Service file {index} failed SHA-256 verification.")
        target = root
        parts = relative.split("/")
        for part in parts[:-1]:
            target = target / part
            try:
                info = target.lstat()
            except FileNotFoundError:
                target.mkdir(mode=0o700)
                info = target.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                raise ServiceArchiveEnvironmentError("generated_file_parent_invalid", f"Generated Service file {index} has an unsafe parent path.")
        target = target / parts[-1]
        try:
            descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        except FileExistsError as exc:
            if allow_existing_identical:
                try:
                    info = target.lstat()
                    if stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode) and target.read_bytes() == encoded:
                        continue
                except OSError:
                    pass
            raise ServiceArchiveEnvironmentError("generated_file_conflict", f"generated_file_conflict: Generated Service file {index} would overwrite different or unsafe content.") from exc
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
        except BaseException:
            target.unlink(missing_ok=True)
            raise

def _location(value: Any) -> str:
    if (
        not isinstance(value, str) or not value or len(value) > 512
        or value.startswith("/") or "\\\\" in value
        or any(part in {"", ".", ".."} for part in value.split("/"))
    ):
        raise ServiceArchiveEnvironmentError("location_invalid", "Managed Service location is invalid.")
    return value


class ServiceArchiveEnvironmentManager:
    """Stage and atomically publish verified source archives for Service providers."""

    def __init__(self, root: str | os.PathLike[str] | None = None) -> None:
        self.root = Path(root if root is not None else default_service_archive_root()).expanduser().absolute()

    def _generated_file_target(self, provider_installation: dict[str, Any], relative: str) -> tuple[Path, Path]:
        source = self.resolve_published(provider_installation)
        if (
            not isinstance(relative, str) or not relative or len(relative) > 1024
            or relative.startswith("/") or "\\\\" in relative
            or any(part in {"", ".", ".."} or re.fullmatch(r"[A-Za-z0-9_.-]+", part) is None for part in relative.split("/"))
            or relative == _MARKER
        ):
            raise ServiceArchiveEnvironmentError("generated_file_path_invalid", "Generated Service file path is unsafe.")
        target = source.joinpath(*relative.split("/"))
        parent = source
        for part in relative.split("/")[:-1]:
            parent = parent / part
            try:
                info = parent.lstat()
            except FileNotFoundError:
                parent.mkdir(mode=0o700)
                info = parent.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                raise ServiceArchiveEnvironmentError("generated_file_parent_invalid", "Generated Service file has an unsafe parent path.")
        return source, target

    def stage_generated_file(
        self, provider_installation: dict[str, Any], *, operation_id: str,
        index: int, declaration: dict[str, Any],
    ) -> dict[str, Any]:
        """Write one operation-owned staging file without changing the Service source."""
        operation = _identity_part(operation_id, "operation_id")
        if type(index) is not int or index < 0 or index >= 32:
            raise ServiceArchiveEnvironmentError("generated_file_index_invalid", "Generated Service file index is invalid.")
        if not isinstance(declaration, dict) or set(declaration) != {"path", "content", "sha256"}:
            raise ServiceArchiveEnvironmentError("generated_file_invalid", "Generated Service file declaration is invalid.")
        relative, content, digest = declaration["path"], declaration["content"], declaration["sha256"]
        encoded = content.encode("utf-8") if isinstance(content, str) else b""
        if (
            not isinstance(content, str) or len(content) > 65536
            or not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            or hashlib.sha256(encoded).hexdigest() != digest
        ):
            raise ServiceArchiveEnvironmentError("generated_file_digest_invalid", "Generated Service file content or digest is invalid.")
        source, target = self._generated_file_target(provider_installation, relative)
        try:
            existing = target.lstat()
        except FileNotFoundError:
            existing = None
        if existing is not None:
            if stat.S_ISREG(existing.st_mode) and not stat.S_ISLNK(existing.st_mode) and target.read_bytes() == encoded:
                return {
                    "relative_path": relative, "sha256": digest, "created": False,
                    "existing_identity": [existing.st_dev, existing.st_ino, stat.S_IFMT(existing.st_mode)],
                }
            raise ServiceArchiveEnvironmentError("generated_file_conflict", "Generated Service file would overwrite different or unsafe content.")
        stage_root = self.root / ".generated-staging" / operation / provider_installation["installation_id"]
        stage_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if stat.S_ISLNK(stage_root.lstat().st_mode) or not stat.S_ISDIR(stage_root.lstat().st_mode):
            raise ServiceArchiveEnvironmentError("generated_staging_invalid", "Generated-file staging directory is unsafe.")
        staged = stage_root / str(index)
        descriptor = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
        except BaseException:
            staged.unlink(missing_ok=True)
            raise
        info = staged.lstat()
        return {
            "relative_path": relative, "sha256": digest, "created": None,
            "staging_path": str(staged.relative_to(self.root)),
            "staging_identity": [info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)],
            "provider_directory_identity": list(_identity(source)),
        }

    def publish_staged_generated_file(
        self, provider_installation: dict[str, Any], staged_record: dict[str, Any],
    ) -> dict[str, Any]:
        """Atomically link a staged generated file into its published Service source."""
        source, target = self._generated_file_target(provider_installation, staged_record.get("relative_path"))
        relative_stage = staged_record.get("staging_path")
        if not isinstance(relative_stage, str):
            try:
                existing = target.lstat()
            except FileNotFoundError as exc:
                raise ServiceArchiveEnvironmentError("generated_file_changed", "An identical pre-existing generated file disappeared before publication.") from exc
            identity = [existing.st_dev, existing.st_ino, stat.S_IFMT(existing.st_mode)]
            if (
                not stat.S_ISREG(existing.st_mode) or stat.S_ISLNK(existing.st_mode)
                or identity != staged_record.get("existing_identity")
                or hashlib.sha256(target.read_bytes()).hexdigest() != staged_record.get("sha256")
            ):
                raise ServiceArchiveEnvironmentError("generated_file_changed", "An identical pre-existing generated file changed before publication.")
            return {"created": False, "relative_path": staged_record["relative_path"], "sha256": staged_record["sha256"], "target_identity": identity}
        if list(_identity(source)) != staged_record.get("provider_directory_identity"):
            raise ServiceArchiveEnvironmentError("provider_identity_mismatch", "Service source changed during generated-file reconciliation.")
        staged = (self.root / relative_stage).absolute()
        if self.root not in staged.parents or staged.is_symlink():
            raise ServiceArchiveEnvironmentError("generated_staging_invalid", "Generated-file staging path is invalid.")
        info = staged.lstat()
        identity = [info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)]
        if identity != staged_record.get("staging_identity") or not stat.S_ISREG(info.st_mode):
            raise ServiceArchiveEnvironmentError("generated_staging_identity_mismatch", "Generated-file staging identity changed.")
        if hashlib.sha256(staged.read_bytes()).hexdigest() != staged_record["sha256"]:
            raise ServiceArchiveEnvironmentError("generated_staging_digest_mismatch", "Generated-file staging content changed.")
        try:
            os.link(staged, target, follow_symlinks=False)
            created = True
        except FileExistsError:
            target_info = target.lstat()
            if stat.S_ISREG(target_info.st_mode) and not stat.S_ISLNK(target_info.st_mode) and target.read_bytes() == staged.read_bytes():
                created = False
            else:
                raise ServiceArchiveEnvironmentError("generated_file_conflict", "Generated Service file would overwrite different or unsafe content.")
        target_info = target.lstat()
        return {
            "created": created, "relative_path": staged_record["relative_path"],
            "sha256": staged_record["sha256"],
            "target_identity": [target_info.st_dev, target_info.st_ino, stat.S_IFMT(target_info.st_mode)],
            "staging_identity": identity,
        }

    def rollback_staged_generated_file(
        self, provider_installation: dict[str, Any], operation_id: str, index: int,
        staged_record: dict[str, Any] | None,
    ) -> bool:
        """Remove only a generated file still linked to this operation's staging inode."""
        operation = _identity_part(operation_id, "operation_id")
        if type(index) is not int or index < 0 or index >= 32:
            raise ServiceArchiveEnvironmentError("generated_file_index_invalid", "Generated Service file index is invalid.")
        declaration = staged_record or {}
        relative = declaration.get("relative_path")
        source, target = self._generated_file_target(provider_installation, relative)
        stage_root = self.root / ".generated-staging" / operation / provider_installation["installation_id"]
        staged = stage_root / str(index)
        expected = declaration.get("staging_identity")
        removed = False
        try:
            stage_info = staged.lstat()
        except FileNotFoundError:
            stage_info = None
        if stage_info is not None:
            stage_identity = [stage_info.st_dev, stage_info.st_ino, stat.S_IFMT(stage_info.st_mode)]
            if expected is not None and stage_identity != expected:
                raise ServiceArchiveEnvironmentError("generated_staging_identity_mismatch", "Refusing to remove a changed generated-file staging object.")
            if not stat.S_ISREG(stage_info.st_mode) or hashlib.sha256(staged.read_bytes()).hexdigest() != declaration.get("sha256"):
                raise ServiceArchiveEnvironmentError("generated_staging_content_mismatch", "Refusing to remove changed generated-file staging content.")
            try:
                target_info = target.lstat()
            except FileNotFoundError:
                target_info = None
            if target_info is not None and (target_info.st_dev, target_info.st_ino) == (stage_info.st_dev, stage_info.st_ino):
                target.unlink()
                removed = True
            staged.unlink()
        return removed

    def finalize_staged_generated_file(
        self, operation_id: str, provider_installation_id: str, index: int,
        staged_record: dict[str, Any] | None = None,
    ) -> bool:
        operation = _identity_part(operation_id, "operation_id")
        installation = _identity_part(provider_installation_id, "provider_installation_id")
        if type(index) is not int or index < 0 or index >= 32:
            raise ServiceArchiveEnvironmentError("generated_file_index_invalid", "Generated Service file index is invalid.")
        staged = self.root / ".generated-staging" / operation / installation / str(index)
        try:
            info = staged.lstat()
        except FileNotFoundError:
            return False
        if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
            raise ServiceArchiveEnvironmentError("generated_staging_invalid", "Refusing to finalize a non-regular generated-file staging object.")
        if staged_record is not None:
            identity = [info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)]
            if identity != staged_record.get("staging_identity") or hashlib.sha256(staged.read_bytes()).hexdigest() != staged_record.get("sha256"):
                raise ServiceArchiveEnvironmentError("generated_staging_identity_mismatch", "Refusing to finalize a changed generated-file staging object.")
        staged.unlink()
        return True

    def materialize_generated_files(
        self, provider_installation: dict[str, Any], declarations: Any,
    ) -> Path:
        """Apply an updated package's hash-pinned generated files to its published Service source.

        Existing identical files are accepted for retry safety; differing files
        and unsafe paths are never overwritten.
        """
        target = self.resolve_published(provider_installation)
        _write_generated_files(target, declarations, allow_existing_identical=True)
        return target

    def stage(
        self,
        *,
        provider_installation_id: str,
        provider_id: str,
        provider_version: str,
        operation_id: str,
        location_id: str,
        archive: dict[str, Any],
        on_staging_created: Callable[[Path, tuple[int, int, int]], None] | None = None,
    ) -> StagedServiceArchive:
        installation = _identity_part(provider_installation_id, "provider_installation_id")
        if not isinstance(provider_id, str) or not provider_id or len(provider_id) > 128:
            raise ServiceArchiveEnvironmentError("provider_id_invalid", "Provider ID is invalid.")
        provider = provider_id
        operation = _identity_part(operation_id, "operation_id")
        if not isinstance(provider_version, str) or not provider_version or len(provider_version) > 128:
            raise ServiceArchiveEnvironmentError("provider_version_invalid", "Provider version is invalid.")
        location = _location(location_id)
        if not isinstance(archive, dict) or not {"url", "sha256", "revision", "strip_prefix"}.issubset(archive) or bool(set(archive) - {"url", "sha256", "revision", "strip_prefix", "generated_files"}):
            raise ServiceArchiveEnvironmentError("archive_declaration_invalid", "Service archive declaration is invalid.")
        if not isinstance(archive.get("revision"), str) or not re.fullmatch(r"[0-9a-f]{7,64}", archive["revision"]):
            raise ServiceArchiveEnvironmentError("archive_revision_invalid", "Service archive revision is invalid.")
        staging_root = self.root / ".staging"
        staging_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if stat.S_ISLNK(staging_root.lstat().st_mode):
            raise ServiceArchiveEnvironmentError("staging_root_invalid", "Service staging root must not be a symlink.")
        stage_path = staging_root / f"{operation}--{installation}"
        captured: dict[str, tuple[int, int, int]] = {}

        def persist(path: Path, identity: tuple[int, int, int]) -> None:
            captured["identity"] = identity
            if on_staging_created is not None:
                on_staging_created(path, identity)

        try:
            materialized = materialize_service_archive(
                archive["url"], archive["sha256"], archive["strip_prefix"],
                stage_path, on_destination_created=persist,
            )
            _write_generated_files(stage_path, archive.get("generated_files"))
            identity = captured.get("identity")
            if identity is None or _identity(stage_path) != identity:
                raise ServiceArchiveEnvironmentError("staging_identity_invalid", "Staged Service source identity was not durably captured.")
            return StagedServiceArchive(
                installation, provider, provider_version, operation, location,
                archive['revision'], identity, materialized,
            )
        except ServiceArchiveEnvironmentError:
            raise
        except ServiceArchiveError as exc:
            raise ServiceArchiveEnvironmentError(str(exc), "Pinned Service source archive could not be materialized.") from exc

    def publish(self, staged: StagedServiceArchive) -> PublishedServiceArchive:
        if not isinstance(staged, StagedServiceArchive):
            raise ServiceArchiveEnvironmentError("staged_archive_invalid", "A staged Service source archive is required.")
        expected_stage = self.root / ".staging" / f"{staged.operation_id}--{staged.provider_installation_id}"
        if staged.archive.path != expected_stage or _identity(expected_stage) != staged.directory_identity:
            raise ServiceArchiveEnvironmentError("staging_identity_mismatch", "Staged Service source does not match its manager-owned identity.")
        target = self.root / "providers" / Path(*_location(staged.location_id).split("/"))
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if target.exists() or target.is_symlink():
            raise ServiceArchiveEnvironmentError("provider_target_exists", "Managed Service source target already exists.")
        marker = {
            "schema": 1,
            "provider_installation_id": staged.provider_installation_id,
            "provider_id": staged.provider_id,
            "provider_version": staged.provider_version,
            "operation_id": staged.operation_id,
            "location_id": staged.location_id,
            "sha256": staged.archive.sha256,
            "revision": staged.revision,
        }
        marker_path = expected_stage / _MARKER
        try:
            descriptor = os.open(marker_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(marker, stream, sort_keys=True, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.rename(expected_stage, target)
        except FileExistsError as exc:
            raise ServiceArchiveEnvironmentError("ownership_marker_exists", "Staged Service source already has an ownership marker.") from exc
        except OSError as exc:
            raise ServiceArchiveEnvironmentError("provider_publish_failed", "Managed Service source could not be published.") from exc
        identity = _identity(target)
        if identity != staged.directory_identity:
            raise ServiceArchiveEnvironmentError("provider_identity_changed", "Published Service source changed directory identity.")
        return PublishedServiceArchive(
            staged.provider_installation_id, staged.provider_id, staged.provider_version,
            staged.operation_id, staged.location_id, staged.revision, identity, target, staged.archive.sha256,
        )

    def rollback_staging_identity(
        self,
        *,
        operation_id: str,
        provider_installation_id: str,
        directory_identity: tuple[int, int, int],
    ) -> bool:
        operation = _identity_part(operation_id, "operation_id")
        installation = _identity_part(provider_installation_id, "provider_installation_id")
        expected = self.root / ".staging" / f"{operation}--{installation}"
        try:
            identity = _identity(expected)
        except FileNotFoundError:
            return False
        if identity != directory_identity:
            raise ServiceArchiveEnvironmentError("staging_identity_mismatch", "Refusing to remove a changed Service staging directory.")
        shutil.rmtree(expected)
        return True

    def remove_published_identity(
        self,
        *,
        provider_installation_id: str,
        provider_id: str,
        provider_version: str,
        operation_id: str,
        location_id: str,
        revision: str,
        sha256: str,
        directory_identity: tuple[int, int, int],
    ) -> bool:
        expected = self.root / "providers" / Path(*_location(location_id).split("/"))
        try:
            identity = _identity(expected)
        except FileNotFoundError:
            return False
        if identity != directory_identity:
            raise ServiceArchiveEnvironmentError("published_identity_mismatch", "Refusing to remove a changed Service provider directory.")
        marker_path = expected / _MARKER
        try:
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ServiceArchiveEnvironmentError("ownership_marker_invalid", "Published Service ownership marker is unavailable.") from exc
        expected_marker = {
            "schema": 1,
            "provider_installation_id": provider_installation_id,
            "provider_id": provider_id,
            "provider_version": provider_version,
            "operation_id": operation_id,
            "location_id": location_id,
            "sha256": sha256,
            "revision": revision,
        }
        if marker != expected_marker:
            raise ServiceArchiveEnvironmentError("ownership_marker_mismatch", "Published Service ownership marker does not match this operation.")
        shutil.rmtree(expected)
        return True

    def remove_published_provider_record(self, provider_installation: dict[str, Any]) -> bool:
        """Remove an obsolete archive provider only when its published marker matches its graph record."""
        if not isinstance(provider_installation, dict):
            raise ServiceArchiveEnvironmentError("provider_record_invalid", "A committed Service provider record is required.")
        provisioning = provider_installation.get("provisioning")
        archive = provisioning.get("archive") if isinstance(provisioning, dict) else None
        if (
            provider_installation.get("kind") != "service"
            or not isinstance(archive, dict)
            or provisioning.get("strategy") != "managed-service-archive"
        ):
            raise ServiceArchiveEnvironmentError("provider_record_invalid", "Provider is not an archive-backed Service.")
        location = _location(provider_installation.get("location_id"))
        target = self.root / "providers" / Path(*location.split("/"))
        try:
            identity = _identity(target)
        except FileNotFoundError:
            return False
        marker_path = target / _MARKER
        try:
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ServiceArchiveEnvironmentError("ownership_marker_invalid", "Published Service ownership marker is unavailable.") from exc
        operation_id = marker.get("operation_id") if isinstance(marker, dict) else None
        if not isinstance(operation_id, str) or _ID.fullmatch(operation_id) is None:
            raise ServiceArchiveEnvironmentError("ownership_marker_invalid", "Published Service operation identity is invalid.")
        return self.remove_published_identity(
            provider_installation_id=provider_installation["installation_id"],
            provider_id=provider_installation["provider_id"],
            provider_version=provider_installation["provider_version"],
            operation_id=operation_id,
            location_id=location,
            revision=archive.get("revision"),
            sha256=archive.get("sha256"),
            directory_identity=identity,
        )

    def resolve_published(self, provider_installation: dict[str, Any]) -> Path:
        if not isinstance(provider_installation, dict):
            raise ServiceArchiveEnvironmentError("provider_record_invalid", "A committed Service provider record is required.")
        provisioning = provider_installation.get("provisioning")
        if (
            provider_installation.get("kind") != "service"
            or provider_installation.get("verification_status") != "verified"
            or provider_installation.get("lifecycle_state") != "installed"
            or not isinstance(provisioning, dict)
            or provisioning.get("strategy") != "managed-service-archive"
            or not isinstance(provisioning.get("archive"), dict)
        ):
            raise ServiceArchiveEnvironmentError("provider_record_invalid", "Provider is not an installed archive-backed Service.")
        archive = provisioning["archive"]
        location = _location(provider_installation.get("location_id"))
        target = self.root / "providers" / Path(*location.split("/"))
        identity = _identity(target)
        marker_path = target / _MARKER
        try:
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ServiceArchiveEnvironmentError("ownership_marker_invalid", "Published Service ownership marker is unavailable.") from exc
        expected = {
            "schema": 1,
            "provider_installation_id": provider_installation.get("installation_id"),
            "provider_id": provider_installation.get("provider_id"),
            "provider_version": provider_installation.get("provider_version"),
            "operation_id": marker.get("operation_id"),
            "location_id": location,
            "sha256": archive.get("sha256"),
            "revision": archive.get("revision"),
        }
        if marker != expected:
            raise ServiceArchiveEnvironmentError("ownership_marker_mismatch", "Published Service source does not match the committed provider record.")
        return target

    def rollback_staged(self, staged: StagedServiceArchive) -> bool:
        expected = self.root / ".staging" / f"{staged.operation_id}--{staged.provider_installation_id}"
        try:
            identity = _identity(expected)
        except FileNotFoundError:
            return False
        if identity != staged.directory_identity:
            raise ServiceArchiveEnvironmentError("staging_identity_mismatch", "Refusing to remove a changed Service staging directory.")
        shutil.rmtree(expected)
        return True

    def remove_published(self, published: PublishedServiceArchive) -> bool:
        expected = self.root / "providers" / Path(*_location(published.location_id).split("/"))
        if published.path != expected:
            raise ServiceArchiveEnvironmentError("published_path_mismatch", "Published Service path does not match its manager location.")
        try:
            identity = _identity(expected)
        except FileNotFoundError:
            return False
        if identity != published.directory_identity:
            raise ServiceArchiveEnvironmentError("published_identity_mismatch", "Refusing to remove a changed Service provider directory.")
        marker = expected / _MARKER
        try:
            data = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ServiceArchiveEnvironmentError("ownership_marker_invalid", "Published Service ownership marker is unavailable.") from exc
        if (
            data.get("provider_installation_id") != published.provider_installation_id
            or data.get("operation_id") != published.operation_id
            or data.get("sha256") != published.sha256
            or data.get("revision") != published.revision
        ):
            raise ServiceArchiveEnvironmentError("ownership_marker_mismatch", "Published Service ownership marker does not match this operation.")
        shutil.rmtree(expected)
        return True


__all__ = [
    "ServiceArchiveEnvironmentError",
    "StagedServiceArchive",
    "PublishedServiceArchive",
    "ServiceArchiveEnvironmentManager",
    "default_service_archive_root",
]
