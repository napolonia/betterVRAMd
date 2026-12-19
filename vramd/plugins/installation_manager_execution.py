"""Journaled package-payload staging for Installation Manager install operations.

This module connects the immutable plan/journal to the existing package installer.
It deliberately stops before provider provisioning, package publication, registry
publication, and manager graph commit.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import stat
from typing import Any, Mapping

from .python_lockfile import (
    MAX_PYTHON_LOCKFILE_BYTES,
    PythonLockfileError,
    ValidatedPythonLockfile,
    validate_python_lockfile,
)

from .installation import (
    PackageInstallationError,
    StagedPackageInstallation,
    default_plugin_root,
    prepare_package_install,
)
from .installation_manager_plans import operation_id_for_plan
from .installation_manager_state import (
    InstallationManagerStateError,
    InstallationManagerStateStore,
    manager_graph_snapshot_digest,
)


class InstallationExecutionError(ValueError):
    """A journaled Installation Manager execution step could not be prepared."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def _plan_body(plan: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
    if not isinstance(plan, Mapping):
        raise InstallationExecutionError("invalid_plan", "An immutable install plan is required.")
    body = dict(plan)
    digest = body.pop("plan_digest", None)
    if not isinstance(digest, str) or len(digest) != 64:
        raise InstallationExecutionError("invalid_plan", "The install plan must carry its canonical digest.")
    return body, digest


def _verify_source_pin(source_path: str | os.PathLike[str], expected_sha256: str) -> None:
    try:
        path = Path(source_path).expanduser()
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise InstallationExecutionError(
                "invalid_package_source", "Package source must be a regular, non-linked file."
            )
        with path.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
    except InstallationExecutionError:
        raise
    except OSError as exc:
        raise InstallationExecutionError(
            "package_source_unavailable", "The pinned package source could not be read."
        ) from exc
    if actual != expected_sha256:
        raise InstallationExecutionError(
            "package_source_mismatch", "Package source does not match the immutable plan SHA-256 pin."
        )


def stage_package_install_operation(
    store: InstallationManagerStateStore,
    plan: Mapping[str, Any],
    source_path: str | os.PathLike[str],
    *,
    managed_root: str | os.PathLike[str] | None = None,
) -> StagedPackageInstallation:
    """Journal and materialize the package payload for an existing planned install.

    The operation must already have been created with create_operation_from_plan().
    The function validates that exact snapshot and graph digest, transitions to
    applying, records both step intents, and persists the operation-owned staging
    directory identity before prepare_package_install materializes package files.

    The returned package handle remains unpublished and retains the package
    installation lock. Its caller owns the next transaction steps and must either
    publish it or roll it back/close it.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    body, digest = _plan_body(plan)
    if body.get("operation_type") != "install" or body.get("executable") is not True:
        raise InstallationExecutionError("unsupported_operation", "Only executable package install plans can stage package payloads.")
    package = body.get("package")
    source_pin = body.get("package_source")
    if not isinstance(package, dict) or set(package) != {"plugin_id", "version"}:
        raise InstallationExecutionError("invalid_package_target", "Install plan package identity is invalid.")
    if not isinstance(source_pin, dict) or source_pin.get("source_type") != "package-payload":
        raise InstallationExecutionError("invalid_package_source", "Install plan must pin a package-payload source.")
    expected_sha256 = source_pin.get("sha256")
    if not isinstance(expected_sha256, str) or len(expected_sha256) != 64 or any(
        char not in "0123456789abcdef" for char in expected_sha256
    ):
        raise InstallationExecutionError("missing_package_digest", "Install execution requires a SHA-256 package source pin.")

    operation_id = operation_id_for_plan(plan)
    state = store.read_state()
    operation = next(
        (item for item in state["operations"] if item["operation_id"] == operation_id),
        None,
    )
    if operation is None:
        raise InstallationExecutionError(
            "operation_not_journaled", "Persist the immutable plan with create_operation_from_plan() before execution."
        )
    if (
        operation["phase"] != "planned"
        or operation["commit_marker"]
        or operation["plan_digest"] != digest
        or operation["plan_snapshot"] != body
    ):
        raise InstallationExecutionError(
            "operation_not_planned", "The journal entry is not the exact planned operation for this install."
        )
    expected_graph_digest = body.get("manager_graph_snapshot_digest")
    if not isinstance(expected_graph_digest, str) or manager_graph_snapshot_digest(state) != expected_graph_digest:
        raise InstallationExecutionError(
            "stale_graph_snapshot", "Manager dependency graph changed after this operation was planned."
        )

    _verify_source_pin(source_path, expected_sha256)
    plugin_id = package["plugin_id"]
    plugin_version = package["version"]
    root = (Path(managed_root).expanduser() if managed_root is not None else default_plugin_root()).absolute()
    suffix = operation_id.removeprefix("op_")
    staging_name = f".bvrplugin-staging-op_{suffix}"
    staging_step = "package_staging_directory"
    materialize_step = "package_payload_materialization"

    # Recheck the canonical package target before entering applying. The package
    # installer repeats this check while holding its own install lock.
    try:
        root_info = root.lstat()
    except FileNotFoundError:
        root_info = None
    except OSError as exc:
        raise InstallationExecutionError(
            "package_root_unavailable", "Managed package root could not be inspected."
        ) from exc
    if root_info is not None and (stat.S_ISLNK(root_info.st_mode) or not stat.S_ISDIR(root_info.st_mode)):
        raise InstallationExecutionError(
            "unsafe_package_root", "Managed package root must be a real directory."
        )
    target = root / plugin_id
    try:
        target.lstat()
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise InstallationExecutionError(
            "package_target_unavailable", "Canonical package target could not be inspected."
        ) from exc
    else:
        raise InstallationExecutionError(
            "package_already_installed", "The canonical package target already exists."
        )

    store.transition_operation(operation_id, "applying")
    store.record_operation_step_intent(
        operation_id,
        step_id=staging_step,
        action="create_package_staging_directory",
        compensation={
            "action": "remove_operation_owned_package_directory",
            "location": staging_name,
            "identity_required": True,
        },
    )
    store.record_operation_step_intent(
        operation_id,
        step_id=materialize_step,
        action="materialize_package_payload",
        compensation={
            "action": "remove_operation_owned_package_directory",
            "location": staging_name,
            "identity_step": staging_step,
        },
    )

    captured: dict[str, Any] = {}

    def persist_staging_identity(path: Path, identity: tuple[int, int, int]) -> None:
        relative = path.relative_to(root).as_posix()
        captured["location"] = relative
        captured["identity"] = list(identity)
        store.record_operation_step_result(
            operation_id,
            staging_step,
            result={
                "location": relative,
                "directory_identity": list(identity),
            },
        )

    staged: StagedPackageInstallation | None = None
    try:
        staged = prepare_package_install(
            source_path,
            root,
            expected_sha256=expected_sha256,
            staging_name=staging_name,
            on_staging_created=persist_staging_identity,
        )
        if staged.plugin_id != plugin_id or staged.plugin_version != plugin_version:
            raise InstallationExecutionError(
                "package_plan_mismatch", "Materialized package identity does not match the immutable plan."
            )
        store.record_operation_step_result(
            operation_id,
            materialize_step,
            result={
                "plugin_id": staged.plugin_id,
                "plugin_version": staged.plugin_version,
                "location": captured["location"],
                "directory_identity": captured["identity"],
            },
        )
        return staged
    except Exception as exc:
        rollback_failed = False
        if staged is not None:
            try:
                staged.rollback()
            except Exception:
                rollback_failed = True
        try:
            current = store.read_state()
            current_operation = next(
                item for item in current["operations"] if item["operation_id"] == operation_id
            )
            for step_id in (staging_step, materialize_step):
                step = next(item for item in current_operation["steps"] if item["step_id"] == step_id)
                if step["status"] == "intent":
                    store.record_operation_step_result(
                        operation_id,
                        step_id,
                        status="failed",
                        result={"error_type": type(exc).__name__},
                    )
            current = store.read_state()
            current_operation = next(
                item for item in current["operations"] if item["operation_id"] == operation_id
            )
            if current_operation["phase"] == "applying":
                if rollback_failed:
                    store.transition_operation(
                        operation_id, "compensating",
                        outcome="package_staging_compensation_pending",
                    )
                else:
                    store.transition_operation(operation_id, "failed", outcome="package_staging_failed")
        except Exception:
            # Leave the durable applying intent intact if journal persistence
            # itself fails; restart recovery must classify it rather than guess.
            pass
        if isinstance(exc, (InstallationExecutionError, PackageInstallationError, InstallationManagerStateError)):
            raise
        raise InstallationExecutionError(
            "package_staging_failed", "Package payload could not be staged for this operation."
        ) from exc


def load_package_python_provider_lockfile(
    staged_package: StagedPackageInstallation,
    lockfile_reference: str,
) -> ValidatedPythonLockfile:
    """Read and validate one manifest-declared package-relative Python lockfile.

    Every path component is inspected without following symlinks. The reference
    must use the same safe relative JSON path contract as manifest validation.
    """
    if not isinstance(staged_package, StagedPackageInstallation):
        raise InstallationExecutionError("invalid_staged_package", "An open staged package handle is required.")
    if (
        not isinstance(lockfile_reference, str)
        or not lockfile_reference
        or len(lockfile_reference) > 512
        or not re.fullmatch(
            r"[A-Za-z0-9_-][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*\.json",
            lockfile_reference,
        )
        or any(part in {".", ".."} for part in lockfile_reference.split("/"))
    ):
        raise InstallationExecutionError("invalid_lockfile_reference", "Provider lockfile reference must be a safe package-relative JSON path.")

    root = staged_package.staging_dir
    current = root
    parts = lockfile_reference.split("/")
    for part in parts[:-1]:
        current = current / part
        try:
            info = current.lstat()
        except OSError as exc:
            raise InstallationExecutionError("provider_lockfile_unavailable", "A package lockfile directory is unavailable.") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise InstallationExecutionError("unsafe_provider_lockfile", "Provider lockfile path contains a symlink or non-directory.")
    target = current / parts[-1]
    try:
        info = target.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise InstallationExecutionError("unsafe_provider_lockfile", "Provider lockfile must be a regular, non-linked file.")
        if info.st_size > MAX_PYTHON_LOCKFILE_BYTES:
            raise InstallationExecutionError("provider_lockfile_too_large", "Provider lockfile exceeds the supported size.")
        descriptor = os.open(
            target,
            os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0),
        )
        with os.fdopen(descriptor, "rb") as stream:
            opened_info = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened_info.st_mode):
                raise InstallationExecutionError("unsafe_provider_lockfile", "Provider lockfile must be a regular file.")
            payload = stream.read(MAX_PYTHON_LOCKFILE_BYTES + 1)
    except InstallationExecutionError:
        raise
    except OSError as exc:
        raise InstallationExecutionError("provider_lockfile_unavailable", "Provider lockfile could not be read.") from exc
    if len(payload) > MAX_PYTHON_LOCKFILE_BYTES:
        raise InstallationExecutionError("provider_lockfile_too_large", "Provider lockfile exceeds the supported size.")
    try:
        return validate_python_lockfile(payload)
    except PythonLockfileError as exc:
        raise InstallationExecutionError("invalid_provider_lockfile", "Provider lockfile failed strict validation.") from exc


__all__ = ["InstallationExecutionError", "load_package_python_provider_lockfile", "stage_package_install_operation"]
