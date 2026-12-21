"""Journaled package and provider orchestration for install operations.

This module connects immutable install plans and journal steps to the existing
package installer, Python environment manager, artifact cache, and wheel installer.
It stages and publishes package content, provisions Python runtimes, verifies
package-payload Integration providers, then commits the manager graph before
registry publication.
"""
from __future__ import annotations

from dataclasses import dataclass
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
from typing import Any, Mapping

from .python_lockfile import (
    MAX_PYTHON_LOCKFILE_BYTES,
    PythonLockfileError,
    ValidatedPythonLockfile,
    validate_python_lockfile,
)

from .python_provider_environment import (
    PythonProviderEnvironmentError,
    PythonProviderEnvironmentManager,
    PublishedPythonEnvironment,
    StagedPythonEnvironment,
)
from .service_archive_environment import (
    ServiceArchiveEnvironmentError,
    ServiceArchiveEnvironmentManager,
    StagedServiceArchive,
    PublishedServiceArchive,
)
from .python_provider_wheel_installation import (
    PythonProviderWheelInstallationError,
    PythonProviderWheelInstallationResult,
    install_provider_wheel_set,
)

from .installation import (
    PackageInstallationError,
    PackageInstallationResult,
    StagedPackageInstallation,
    StagedPackageReplacement,
    _directory_identity,
    default_plugin_root,
    prepare_package_install,
    prepare_package_replacement,
)
from .installation_manager_plans import canonical_json_digest as canonical_plan_digest, operation_id_for_plan
from .registry import PluginRegistry, PluginRegistryEntry, PluginRegistryError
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
                "managed_root": str(root),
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



def stage_package_replacement_operation(
    store: InstallationManagerStateStore,
    plan: Mapping[str, Any],
    source_path: str | os.PathLike[str],
    *,
    managed_root: str | os.PathLike[str] | None = None,
) -> StagedPackageReplacement:
    """Journal and materialize an update replacement without touching its predecessor.

    The update must already exist as the exact immutable planned operation.
    The predecessor directory identity and operation-owned staging identity are
    persisted before package payload materialization. Publication is a separate
    transaction step and is deliberately not performed here.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    body, digest = _plan_body(plan)
    if body.get("operation_type") != "update" or body.get("executable") is not True:
        raise InstallationExecutionError("unsupported_operation", "Only executable package update plans can stage replacements.")
    package = body.get("package")
    source_pin = body.get("package_source")
    if not isinstance(package, dict) or set(package) != {"plugin_id", "version"}:
        raise InstallationExecutionError("invalid_package_target", "Update plan package identity is invalid.")
    if not isinstance(source_pin, dict) or source_pin.get("source_type") != "package-payload":
        raise InstallationExecutionError("invalid_package_source", "Update plan must pin a package-payload source.")
    expected_sha256 = source_pin.get("sha256")
    if not isinstance(expected_sha256, str) or len(expected_sha256) != 64 or any(
        char not in "0123456789abcdef" for char in expected_sha256
    ):
        raise InstallationExecutionError("missing_package_digest", "Update execution requires a SHA-256 package source pin.")

    operation_id = operation_id_for_plan(plan)
    state = store.read_state()
    operation = next(
        (item for item in state["operations"] if item["operation_id"] == operation_id),
        None,
    )
    if operation is None:
        raise InstallationExecutionError("operation_not_journaled", "Persist the immutable update plan before execution.")
    if (
        operation["phase"] != "planned"
        or operation["commit_marker"]
        or operation["operation_type"] != "update"
        or operation["plan_digest"] != digest
        or operation["plan_snapshot"] != body
    ):
        raise InstallationExecutionError("operation_not_planned", "The journal entry is not the exact planned update operation.")
    expected_graph_digest = body.get("manager_graph_snapshot_digest")
    if not isinstance(expected_graph_digest, str) or manager_graph_snapshot_digest(state) != expected_graph_digest:
        raise InstallationExecutionError("stale_graph_snapshot", "Manager dependency graph changed after this update was planned.")

    _verify_source_pin(source_path, expected_sha256)
    plugin_id = package["plugin_id"]
    plugin_version = package["version"]
    root = (Path(managed_root).expanduser() if managed_root is not None else default_plugin_root()).absolute()
    suffix = operation_id.removeprefix("op_")
    staging_name = f".bvrplugin-staging-op_{suffix}"
    predecessor_step = "package_predecessor_identity"
    staging_step = "replacement_package_staging_directory"
    materialize_step = "replacement_package_payload_materialization"

    try:
        root_info = root.lstat()
    except FileNotFoundError:
        raise InstallationExecutionError("package_root_unavailable", "Managed package root does not exist for replacement.")
    except OSError as exc:
        raise InstallationExecutionError("package_root_unavailable", "Managed package root could not be inspected.") from exc
    if stat.S_ISLNK(root_info.st_mode) or not stat.S_ISDIR(root_info.st_mode):
        raise InstallationExecutionError("unsafe_package_root", "Managed package root must be a real directory.")
    target = root / plugin_id
    try:
        target_info = target.lstat()
    except OSError as exc:
        raise InstallationExecutionError("replacement_target_missing", "Installed package target is unavailable.") from exc
    if stat.S_ISLNK(target_info.st_mode) or not stat.S_ISDIR(target_info.st_mode):
        raise InstallationExecutionError("unsafe_replacement_target", "Installed package target must be a real directory.")
    predecessor_identity = (
        target_info.st_dev, target_info.st_ino, stat.S_IFMT(target_info.st_mode)
    )

    store.transition_operation(operation_id, "applying")
    store.record_operation_step_intent(
        operation_id,
        step_id=predecessor_step,
        action="capture_installed_package_directory_identity",
        compensation=None,
    )
    store.record_operation_step_result(
        operation_id,
        predecessor_step,
        result={
            "plugin_id": plugin_id,
            "location": plugin_id,
            "managed_root": str(root),
            "directory_identity": list(predecessor_identity),
        },
    )
    store.record_operation_step_intent(
        operation_id,
        step_id=staging_step,
        action="create_replacement_package_staging_directory",
        compensation={
            "action": "remove_operation_owned_package_directory",
            "location": staging_name,
            "identity_required": True,
        },
    )
    store.record_operation_step_intent(
        operation_id,
        step_id=materialize_step,
        action="materialize_replacement_package_payload",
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
                "managed_root": str(root),
                "directory_identity": list(identity),
            },
        )

    staged: StagedPackageReplacement | None = None
    try:
        staged = prepare_package_replacement(
            source_path,
            root,
            expected_sha256=expected_sha256,
            staging_name=staging_name,
            on_staging_created=persist_staging_identity,
        )
        if staged.plugin_id != plugin_id or staged.plugin_version != plugin_version:
            raise InstallationExecutionError(
                "package_plan_mismatch", "Materialized replacement identity does not match the immutable update plan."
            )
        if staged.old_directory_identity != predecessor_identity:
            raise InstallationExecutionError(
                "replacement_predecessor_changed", "Installed package identity changed while replacement was staged."
            )
        store.record_operation_step_result(
            operation_id,
            materialize_step,
            result={
                "plugin_id": staged.plugin_id,
                "plugin_version": staged.plugin_version,
                "location": captured["location"],
                "directory_identity": captured["identity"],
                "predecessor_directory_identity": list(predecessor_identity),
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
                        operation_id, step_id, status="failed",
                        result={"error_type": type(exc).__name__},
                    )
            current = store.read_state()
            current_operation = next(
                item for item in current["operations"] if item["operation_id"] == operation_id
            )
            if current_operation["phase"] == "applying":
                store.transition_operation(
                    operation_id,
                    "compensating" if rollback_failed else "failed",
                    outcome="package_replacement_staging_compensation_pending" if rollback_failed else "package_replacement_staging_failed",
                )
        except Exception:
            pass
        if isinstance(exc, (InstallationExecutionError, PackageInstallationError, InstallationManagerStateError)):
            raise
        raise InstallationExecutionError(
            "package_replacement_staging_failed", "Replacement package payload could not be staged."
        ) from exc


def publish_package_replacement_operation(
    store: InstallationManagerStateStore,
    plan: Mapping[str, Any],
    staged_package: StagedPackageReplacement,
) -> StagedPackageReplacement:
    """Journal predecessor quarantine and replacement publication as separate mutations.

    The predecessor remains in its identity-checked quarantine after this
    function returns. Only the later update graph commit and cleanup path may
    finalize it.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(staged_package, StagedPackageReplacement):
        raise InstallationExecutionError("invalid_staged_package", "An open staged package replacement is required.")
    body, digest = _plan_body(plan)
    if body.get("operation_type") != "update" or body.get("executable") is not True:
        raise InstallationExecutionError("unsupported_operation", "Only executable package update plans can publish replacements.")
    operation_id = operation_id_for_plan(plan)
    state = store.read_state()
    operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
    if (
        operation is None or operation["phase"] != "applying" or operation["commit_marker"]
        or operation["plan_digest"] != digest or operation["plan_snapshot"] != body
    ):
        raise InstallationExecutionError("operation_not_applying", "The exact journaled update operation must be applying before replacement publication.")
    package = body.get("package")
    if (
        not isinstance(package, dict)
        or staged_package.plugin_id != package.get("plugin_id")
        or staged_package.plugin_version != package.get("version")
    ):
        raise InstallationExecutionError("package_plan_mismatch", "Staged replacement does not match the immutable update plan.")
    steps = {item["step_id"]: item for item in operation["steps"]}
    required = (
        "package_predecessor_identity",
        "replacement_package_staging_directory",
        "replacement_package_payload_materialization",
    )
    if any(step_id not in steps or steps[step_id]["status"] != "completed" for step_id in required):
        raise InstallationExecutionError("replacement_stage_not_journaled", "Predecessor, staging and materialization identities must be journaled before publication.")
    predecessor = steps["package_predecessor_identity"]["result"].get("directory_identity")
    staged_identity = steps["replacement_package_staging_directory"]["result"].get("directory_identity")
    materialized_identity = steps["replacement_package_payload_materialization"]["result"].get("directory_identity")
    if (
        predecessor != list(staged_package.old_directory_identity)
        or staged_identity != list(staged_package.replacement_directory_identity)
        or materialized_identity != staged_identity
    ):
        raise InstallationExecutionError("replacement_identity_mismatch", "Staged replacement identities differ from the journal.")
    root = steps["package_predecessor_identity"]["result"].get("managed_root")
    if not isinstance(root, str) or Path(root) != staged_package.install_dir.parent:
        raise InstallationExecutionError("managed_root_mismatch", "Staged replacement root differs from the journal.")
    quarantine_step = "replacement_predecessor_quarantine"
    publication_step = "replacement_package_directory_publication"

    store.record_operation_step_intent(
        operation_id,
        step_id=quarantine_step,
        action="quarantine_installed_package_predecessor",
        compensation={
            "action": "restore_quarantined_package_predecessor",
            "location": staged_package.quarantine_dir.name,
            "identity_step": "package_predecessor_identity",
        },
    )
    try:
        staged_package.quarantine_predecessor()
        quarantine_identity = _directory_identity(staged_package.quarantine_dir)
        if quarantine_identity != staged_package.old_directory_identity:
            raise InstallationExecutionError("replacement_quarantine_identity_mismatch", "Quarantined predecessor identity changed.")
        store.record_operation_step_result(
            operation_id,
            quarantine_step,
            result={
                "plugin_id": staged_package.plugin_id,
                "location": staged_package.quarantine_dir.name,
                "managed_root": str(staged_package.install_dir.parent),
                "directory_identity": list(quarantine_identity),
            },
        )
    except Exception as exc:
        try:
            current = store.read_state()
            current_op = next(item for item in current["operations"] if item["operation_id"] == operation_id)
            pending = next(item for item in current_op["steps"] if item["step_id"] == quarantine_step)
            if pending["status"] == "intent":
                store.record_operation_step_result(
                    operation_id, quarantine_step, status="failed",
                    result={"error_type": type(exc).__name__},
                )
        except Exception:
            pass
        if isinstance(exc, (InstallationExecutionError, PackageInstallationError, InstallationManagerStateError)):
            raise
        raise InstallationExecutionError("replacement_quarantine_failed", "Installed package predecessor could not be quarantined.") from exc

    store.record_operation_step_intent(
        operation_id,
        step_id=publication_step,
        action="publish_replacement_package_directory",
        compensation={
            "action": "remove_operation_owned_replacement_and_restore_predecessor",
            "location": staged_package.plugin_id,
            "identity_step": "replacement_package_staging_directory",
            "predecessor_step": "package_predecessor_identity",
        },
    )
    try:
        result = staged_package.publish_staged_replacement()
        published_identity = _directory_identity(result.install_dir)
        if published_identity != staged_package.replacement_directory_identity:
            raise InstallationExecutionError("replacement_publication_identity_mismatch", "Published replacement identity differs from staging.")
        store.record_operation_step_result(
            operation_id,
            publication_step,
            result={
                "plugin_id": staged_package.plugin_id,
                "plugin_version": staged_package.plugin_version,
                "location": staged_package.plugin_id,
                "managed_root": str(staged_package.install_dir.parent),
                "directory_identity": list(published_identity),
                "predecessor_quarantine": staged_package.quarantine_dir.name,
                "predecessor_directory_identity": list(staged_package.old_directory_identity),
            },
        )
    except Exception as exc:
        try:
            current = store.read_state()
            current_op = next(item for item in current["operations"] if item["operation_id"] == operation_id)
            pending = next(item for item in current_op["steps"] if item["step_id"] == publication_step)
            if pending["status"] == "intent":
                store.record_operation_step_result(
                    operation_id, publication_step, status="failed",
                    result={"error_type": type(exc).__name__},
                )
        except Exception:
            pass
        if isinstance(exc, (InstallationExecutionError, PackageInstallationError, InstallationManagerStateError)):
            raise
        raise InstallationExecutionError("replacement_publication_failed", "Replacement package directory could not be published.") from exc
    return staged_package


def load_package_python_provider_lockfile(
    staged_package: StagedPackageInstallation,
    lockfile_reference: str,
) -> ValidatedPythonLockfile:
    """Read and validate one manifest-declared package-relative Python lockfile.

    Every path component is inspected without following symlinks. The reference
    must use the same safe relative JSON path contract as manifest validation.
    """
    if not isinstance(staged_package, (StagedPackageInstallation, StagedPackageReplacement)):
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


@dataclass(frozen=True, slots=True)
class StagedPythonProviderInstallation:
    """One operation-owned Python provider environment with its verified wheel closure."""

    provider_installation_id: str
    provider_id: str
    provider_version: str
    directory_identity: tuple[int, int, int]
    environment: StagedPythonEnvironment
    wheel_installation: PythonProviderWheelInstallationResult


@dataclass(frozen=True, slots=True)
class PublishedPythonProviderInstallation:
    """One provider environment atomically published but not yet graph-committed."""

    provider_installation_id: str
    provider_id: str
    provider_version: str
    directory_identity: tuple[int, int, int]
    environment: PublishedPythonEnvironment


@dataclass(frozen=True, slots=True)
class PublishedPackageInstallation:
    """One package directory atomically published but not yet registry/graph committed."""

    plugin_id: str
    plugin_version: str
    directory_identity: tuple[int, int, int]
    result: PackageInstallationResult
    handle: StagedPackageInstallation


@dataclass(frozen=True, slots=True)
class PublishedPackagePayloadProviderInstallation:
    """A package-owned Integration or Service provider verified after publication."""

    provider_installation_id: str
    provider_id: str
    provider_version: str
    plugin_id: str
    component_id: str
    package_directory_identity: tuple[int, int, int]
    package: PublishedPackageInstallation


def publish_package_install_operation(
    store: InstallationManagerStateStore,
    plan: Mapping[str, Any],
    staged_package: StagedPackageInstallation,
) -> PublishedPackageInstallation:
    """Journal publication of the exact staged package directory.

    The canonical package directory remains unregistered and the manager graph
    remains uncommitted. The returned handle retains the package install lock so
    the caller can continue the transaction or compensate the publication.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(staged_package, (StagedPackageInstallation, StagedPackageReplacement)):
        raise InstallationExecutionError("invalid_staged_package", "An open staged package handle is required.")

    body, digest = _plan_body(plan)
    if body.get("operation_type") != "install" or body.get("executable") is not True:
        raise InstallationExecutionError("unsupported_operation", "Only executable package install plans can publish package payloads.")
    operation_id = operation_id_for_plan(plan)
    state = store.read_state()
    operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
    if (
        operation is None
        or operation["phase"] != "applying"
        or operation["commit_marker"]
        or operation["plan_digest"] != digest
        or operation["plan_snapshot"] != body
    ):
        raise InstallationExecutionError("operation_not_applying", "The exact journaled install operation must be applying before package publication.")

    package = body.get("package")
    if (
        not isinstance(package, dict)
        or staged_package.plugin_id != package.get("plugin_id")
        or staged_package.plugin_version != package.get("version")
    ):
        raise InstallationExecutionError("package_plan_mismatch", "The staged package does not match the immutable install plan.")

    staging_step = "package_staging_directory"
    materialize_step = "package_payload_materialization"
    publish_step = "package_directory_publication"
    steps = {item["step_id"]: item for item in operation["steps"]}
    stage_record = steps.get(staging_step)
    materialize_record = steps.get(materialize_step)
    if (
        stage_record is None
        or stage_record["status"] != "completed"
        or materialize_record is None
        or materialize_record["status"] != "completed"
    ):
        raise InstallationExecutionError("package_stage_not_journaled", "The completed package staging and materialization steps must be journaled before publication.")

    staged_path = staged_package.staging_dir
    target = staged_package.install_dir
    try:
        staged_info = staged_path.lstat()
    except OSError as exc:
        raise InstallationExecutionError("package_staging_unavailable", "The staged package directory is unavailable.") from exc
    staged_identity = (staged_info.st_dev, staged_info.st_ino, stat.S_IFMT(staged_info.st_mode))
    if (
        stat.S_ISLNK(staged_info.st_mode)
        or not stat.S_ISDIR(staged_info.st_mode)
        or stage_record["result"].get("directory_identity") != list(staged_identity)
        or materialize_record["result"].get("directory_identity") != list(staged_identity)
        or stage_record["result"].get("location") != staged_path.relative_to(target.parent).as_posix()
        or materialize_record["result"].get("location") != stage_record["result"].get("location")
        or target.name != staged_package.plugin_id
    ):
        raise InstallationExecutionError("package_staging_identity_mismatch", "The staged package does not match its journaled directory identity.")

    try:
        target.lstat()
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise InstallationExecutionError("package_target_unavailable", "The canonical package target could not be inspected.") from exc
    else:
        raise InstallationExecutionError("package_target_exists", "The canonical package target already exists.")

    store.record_operation_step_intent(
        operation_id,
        step_id=publish_step,
        action="publish_package_directory",
        compensation={
            "action": "remove_operation_owned_published_package_directory",
            "location": target.name,
            "identity_step": staging_step,
            "identity_required": True,
        },
    )
    try:
        result = staged_package.publish()
        try:
            published_info = target.lstat()
        except OSError as exc:
            raise InstallationExecutionError("package_publication_unverified", "Published package directory could not be inspected.") from exc
        published_identity = (
            published_info.st_dev,
            published_info.st_ino,
            stat.S_IFMT(published_info.st_mode),
        )
        if (
            result.install_dir != target
            or published_identity != staged_identity
            or stat.S_ISLNK(published_info.st_mode)
            or not stat.S_ISDIR(published_info.st_mode)
        ):
            raise InstallationExecutionError("package_publication_identity_mismatch", "Published package directory does not retain the exact staged identity.")
        store.record_operation_step_result(
            operation_id,
            publish_step,
            result={
                "plugin_id": staged_package.plugin_id,
                "plugin_version": staged_package.plugin_version,
                "location": target.name,
                "managed_root": str(target.parent),
                "directory_identity": list(published_identity),
            },
        )
        return PublishedPackageInstallation(
            plugin_id=staged_package.plugin_id,
            plugin_version=staged_package.plugin_version,
            directory_identity=published_identity,
            result=result,
            handle=staged_package,
        )
    except Exception as exc:
        # Resolve failure only when the original stage remains unchanged and
        # the canonical target is definitely absent. A possible rename is
        # retained as an unresolved intent for restart recovery.
        stage_still_owned = False
        target_exists = False
        try:
            current_info = staged_path.lstat()
            current_identity = (
                current_info.st_dev,
                current_info.st_ino,
                stat.S_IFMT(current_info.st_mode),
            )
            stage_still_owned = (
                current_identity == staged_identity
                and stat.S_ISDIR(current_info.st_mode)
                and not stat.S_ISLNK(current_info.st_mode)
            )
        except OSError:
            pass
        try:
            target.lstat()
            target_exists = True
        except FileNotFoundError:
            target_exists = False
        except OSError:
            target_exists = True
        if stage_still_owned and not target_exists:
            try:
                store.record_operation_step_result(
                    operation_id,
                    publish_step,
                    status="failed",
                    result={"error_type": type(exc).__name__},
                )
            except Exception:
                pass
        if isinstance(exc, (InstallationExecutionError, PackageInstallationError, InstallationManagerStateError)):
            raise
        raise InstallationExecutionError(
            "package_publication_failed",
            "The staged package directory could not be published.",
        ) from exc


def publish_python_provider_installation_operation(
    store: InstallationManagerStateStore,
    plan: Mapping[str, Any],
    staged_provider: StagedPythonProviderInstallation,
    environment_manager: PythonProviderEnvironmentManager,
) -> PublishedPythonProviderInstallation:
    """Journal publication of one staged Python provider environment.

    Publication remains an unreferenced filesystem side effect. The provider
    graph and package registry are deliberately untouched by this operation.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(staged_provider, StagedPythonProviderInstallation):
        raise InstallationExecutionError("invalid_staged_provider", "A staged Python provider installation is required.")
    if not isinstance(environment_manager, PythonProviderEnvironmentManager):
        raise InstallationExecutionError("invalid_environment_manager", "A PythonProviderEnvironmentManager is required.")

    body, digest = _plan_body(plan)
    if body.get("operation_type") not in {"install", "update"} or body.get("executable") is not True:
        raise InstallationExecutionError("unsupported_operation", "Only executable package install or update plans can publish providers.")
    operation_id = operation_id_for_plan(plan)
    state = store.read_state()
    operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
    if (
        operation is None
        or operation["phase"] != "applying"
        or operation["commit_marker"]
        or operation["plan_digest"] != digest
        or operation["plan_snapshot"] != body
    ):
        raise InstallationExecutionError("operation_not_applying", "The exact journaled install operation must be applying before provider publication.")

    providers = body.get("proposed_provider_installations")
    matches = [
        item for item in providers
        if isinstance(item, dict)
        and item.get("installation_id") == staged_provider.provider_installation_id
    ] if isinstance(providers, list) else []
    if len(matches) != 1:
        raise InstallationExecutionError("provider_plan_not_found", "The staged provider is not uniquely present in the immutable install plan.")
    provider = matches[0]
    if (
        provider.get("kind") != "python-runtime"
        or provider.get("provider_id") != staged_provider.provider_id
        or provider.get("provider_version") != staged_provider.provider_version
        or provider.get("location_id") != staged_provider.environment.location_id
        or not isinstance(provider.get("provisioning"), dict)
        or provider["provisioning"].get("strategy") != "python-wheel-set"
    ):
        raise InstallationExecutionError("provider_plan_mismatch", "The staged Python provider does not match its immutable plan proposal.")

    prefix = f"python_provider_{staged_provider.provider_installation_id}"
    stage_step = f"{prefix}_staging"
    publish_step = f"{prefix}_publish"
    steps = {item["step_id"]: item for item in operation["steps"]}
    stage_record = steps.get(stage_step)
    if (
        stage_record is None
        or stage_record["status"] != "completed"
        or stage_record["result"].get("provider_installation_id") != staged_provider.provider_installation_id
        or stage_record["result"].get("directory_identity") != list(staged_provider.directory_identity)
    ):
        raise InstallationExecutionError("provider_stage_not_journaled", "The exact provider staging identity must be journaled before publication.")

    staged_path = staged_provider.environment.path
    expected_stage = environment_manager.root / ".staging" / f"{operation_id}--{staged_provider.provider_installation_id}"
    if staged_path != expected_stage:
        raise InstallationExecutionError("provider_staging_identity_mismatch", "The staged provider path does not match its manager-owned identity.")
    try:
        info = staged_path.lstat()
    except OSError as exc:
        raise InstallationExecutionError("provider_staging_unavailable", "The staged provider directory is unavailable.") from exc
    actual_identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
    if actual_identity != staged_provider.directory_identity or stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise InstallationExecutionError("provider_staging_identity_mismatch", "The staged provider directory no longer has its journaled identity.")

    target = environment_manager.environment_path_for(staged_provider.environment.location_id)
    try:
        target.lstat()
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise InstallationExecutionError("provider_target_unavailable", "The provider publication target could not be inspected.") from exc
    else:
        raise InstallationExecutionError("provider_target_exists", "The provider publication target already exists.")

    store.record_operation_step_intent(
        operation_id,
        step_id=publish_step,
        action="publish_python_provider_environment",
        resource_ids=[staged_provider.provider_installation_id],
        compensation={
            "action": "remove_operation_owned_published_python_provider_environment",
            "location_id": staged_provider.environment.location_id,
            "identity_step": stage_step,
            "identity_required": True,
        },
    )
    try:
        published = environment_manager.publish(
            staged_provider.environment,
            provider_version=staged_provider.provider_version,
        )
        try:
            published_info = published.path.lstat()
        except OSError as exc:
            raise InstallationExecutionError("provider_publication_unverified", "Published provider directory could not be inspected.") from exc
        published_identity = (
            published_info.st_dev,
            published_info.st_ino,
            stat.S_IFMT(published_info.st_mode),
        )
        if (
            published.path != target
            or published_identity != staged_provider.directory_identity
            or stat.S_ISLNK(published_info.st_mode)
            or not stat.S_ISDIR(published_info.st_mode)
        ):
            raise InstallationExecutionError("provider_publication_identity_mismatch", "Published provider directory does not retain the exact staged identity.")
        store.record_operation_step_result(
            operation_id,
            publish_step,
            result={
                "provider_installation_id": staged_provider.provider_installation_id,
                "location": target.relative_to(environment_manager.root).as_posix(),
                "directory_identity": list(published_identity),
                "lock_digest": published.lock_digest,
            },
        )
        return PublishedPythonProviderInstallation(
            provider_installation_id=staged_provider.provider_installation_id,
            provider_id=staged_provider.provider_id,
            provider_version=staged_provider.provider_version,
            directory_identity=published_identity,
            environment=published,
        )
    except Exception as exc:
        # Resolve a failed publication only when the original staging directory
        # is still present with its exact identity and no target was created.
        # If rename may have happened, preserve the unresolved intent for recovery.
        stage_still_owned = False
        target_exists = False
        try:
            current_info = staged_path.lstat()
            current_identity = (
                current_info.st_dev,
                current_info.st_ino,
                stat.S_IFMT(current_info.st_mode),
            )
            stage_still_owned = (
                current_identity == staged_provider.directory_identity
                and stat.S_ISDIR(current_info.st_mode)
                and not stat.S_ISLNK(current_info.st_mode)
            )
        except OSError:
            pass
        try:
            target.lstat()
            target_exists = True
        except FileNotFoundError:
            target_exists = False
        except OSError:
            # An inaccessible target is ambiguous. Keep the durable intent open.
            target_exists = True
        if stage_still_owned and not target_exists:
            try:
                store.record_operation_step_result(
                    operation_id,
                    publish_step,
                    status="failed",
                    result={"error_type": type(exc).__name__},
                )
            except Exception:
                pass
        if isinstance(exc, (InstallationExecutionError, PythonProviderEnvironmentError, InstallationManagerStateError)):
            raise
        raise InstallationExecutionError(
            "python_provider_publication_failed",
            "The staged Python provider environment could not be published.",
        ) from exc


def stage_python_provider_installation_operation(
    store: InstallationManagerStateStore,
    plan: Mapping[str, Any],
    staged_package: StagedPackageInstallation | StagedPackageReplacement,
    provider_installation_id: str,
    environment_manager: PythonProviderEnvironmentManager,
    *,
    artifact_cache: Any = None,
    progress_callback: Any = None,
) -> StagedPythonProviderInstallation:
    """Stage one planned Python wheel-set provider and journal its exact ownership.

    The provider lockfile is read from the already-staged package. The staging
    directory identity is persisted by the environment manager callback before
    CPython environment creation; wheel installation is separately journaled.
    The returned environment remains unpublished and unreferenced.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(staged_package, (StagedPackageInstallation, StagedPackageReplacement)):
        raise InstallationExecutionError("invalid_staged_package", "An open staged package handle is required.")
    if not isinstance(environment_manager, PythonProviderEnvironmentManager):
        raise InstallationExecutionError("invalid_environment_manager", "A PythonProviderEnvironmentManager is required.")

    body, digest = _plan_body(plan)
    if body.get("operation_type") not in {"install", "update"} or body.get("executable") is not True:
        raise InstallationExecutionError("unsupported_operation", "Only executable package install or update plans can stage providers.")
    operation_id = operation_id_for_plan(plan)
    state = store.read_state()
    operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
    if (
        operation is None
        or operation["phase"] != "applying"
        or operation["commit_marker"]
        or operation["plan_digest"] != digest
        or operation["plan_snapshot"] != body
    ):
        raise InstallationExecutionError("operation_not_applying", "The exact journaled install operation must be applying before provider staging.")

    package = body.get("package")
    if (
        not isinstance(package, dict)
        or staged_package.plugin_id != package.get("plugin_id")
        or staged_package.plugin_version != package.get("version")
    ):
        raise InstallationExecutionError("package_plan_mismatch", "The staged package does not match the immutable install plan.")

    providers = body.get("proposed_provider_installations")
    if not isinstance(providers, list):
        raise InstallationExecutionError("invalid_provider_plan", "The install plan provider proposals are invalid.")
    matches = [
        item for item in providers
        if isinstance(item, dict) and item.get("installation_id") == provider_installation_id
    ]
    if len(matches) != 1:
        raise InstallationExecutionError("provider_plan_not_found", "The requested provider installation is not uniquely present in the install plan.")
    provider = matches[0]
    provisioning = provider.get("provisioning")
    if (
        not isinstance(provisioning, dict)
        or provisioning.get("strategy") != "python-wheel-set"
        or provider.get("kind") != "python-runtime"
    ):
        raise InstallationExecutionError(
            "unsupported_provider_strategy",
            "This staging step handles only python-runtime providers using python-wheel-set; other planned strategies remain for their own executors.",
        )
    provider_source = provider.get("source")
    lockfile_reference = provisioning.get("lockfile") or (
        provider_source.get("lock_reference") if isinstance(provider_source, dict) else None
    )
    if not isinstance(lockfile_reference, str) or not lockfile_reference:
        raise InstallationExecutionError("missing_provider_lockfile", "The planned Python provider has no package lockfile reference.")
    location_id = provider.get("location_id")
    provider_id = provider.get("provider_id")
    provider_version = provider.get("provider_version")
    if not all(isinstance(value, str) and value for value in (location_id, provider_id, provider_version)):
        raise InstallationExecutionError("invalid_provider_plan", "The planned Python provider identity is incomplete.")

    lockfile = load_package_python_provider_lockfile(staged_package, lockfile_reference)
    step_prefix = f"python_provider_{provider_installation_id}"
    stage_step = f"{step_prefix}_staging"
    environment_step = f"{step_prefix}_environment"
    wheel_step = f"{step_prefix}_wheels"
    rollback_step = f"{step_prefix}_rollback"
    resource_ids = [provider_installation_id]
    store.record_operation_step_intent(
        operation_id,
        step_id=stage_step,
        action="create_python_provider_staging_directory",
        resource_ids=resource_ids,
        compensation={
            "action": "remove_operation_owned_python_provider_staging_directory",
            "location_id": location_id,
            "identity_required": True,
        },
    )
    store.record_operation_step_intent(
        operation_id,
        step_id=environment_step,
        action="create_python_provider_environment",
        resource_ids=resource_ids,
        compensation={
            "action": "remove_operation_owned_python_provider_staging_directory",
            "identity_step": stage_step,
        },
    )

    captured: dict[str, Any] = {}

    def persist_staging_identity(path: Path, identity: tuple[int, int, int]) -> None:
        relative = path.relative_to(environment_manager.root).as_posix()
        captured["identity"] = identity
        captured["location"] = relative
        store.record_operation_step_result(
            operation_id,
            stage_step,
            result={
                "provider_installation_id": provider_installation_id,
                "location": relative,
                "managed_root": str(environment_manager.root.expanduser().absolute()),
                "directory_identity": list(identity),
            },
        )

    staged_environment: StagedPythonEnvironment | None = None
    wheel_intent_recorded = False
    try:
        staged_environment = environment_manager.stage(
            provider_installation_id=provider_installation_id,
            operation_id=operation_id,
            location_id=location_id,
            lockfile=lockfile,
            on_staging_created=persist_staging_identity,
            progress_callback=progress_callback if callable(progress_callback) else None,
        )
        identity = captured.get("identity")
        if (
            not isinstance(identity, tuple)
            or staged_environment.provider_installation_id != provider_installation_id
            or staged_environment.operation_id != operation_id
            or staged_environment.location_id != location_id
            or staged_environment.lockfile != lockfile
            or staged_environment.path != environment_manager.root / ".staging" / f"{operation_id}--{provider_installation_id}"
        ):
            raise InstallationExecutionError("provider_staging_identity_mismatch", "The provider environment manager returned a stage that does not match its journaled identity.")
        store.record_operation_step_result(
            operation_id,
            environment_step,
            result={
                "provider_installation_id": provider_installation_id,
                "location": captured["location"],
                "directory_identity": list(identity),
                "python_executable": staged_environment.python_executable.relative_to(staged_environment.path).as_posix(),
            },
        )
        store.record_operation_step_intent(
            operation_id,
            step_id=wheel_step,
            action="install_verified_python_provider_wheel_set",
            resource_ids=resource_ids,
            compensation={
                "action": "remove_operation_owned_python_provider_staging_directory",
                "identity_step": stage_step,
            },
        )
        wheel_intent_recorded = True
        if callable(progress_callback):
            wheel_result = install_provider_wheel_set(
                staged_environment, artifact_cache, progress_callback=progress_callback
            )
        else:
            wheel_result = install_provider_wheel_set(staged_environment, artifact_cache)
        store.record_operation_step_result(
            operation_id,
            wheel_step,
            result={
                "wheel_count": wheel_result.wheel_count,
                "file_count": wheel_result.file_count,
                "installed_bytes": wheel_result.installed_bytes,
            },
        )
        return StagedPythonProviderInstallation(
            provider_installation_id=provider_installation_id,
            provider_id=provider_id,
            provider_version=provider_version,
            directory_identity=identity,
            environment=staged_environment,
            wheel_installation=wheel_result,
        )
    except Exception as exc:
        # The environment manager removes its own directory if environment
        # creation fails. Once a handle exists, compensate only after confirming
        # the exact directory identity persisted by the callback.
        if staged_environment is not None and captured.get("identity") is not None:
            try:
                store.record_operation_step_intent(
                    operation_id,
                    step_id=rollback_step,
                    action="rollback_python_provider_staging_directory",
                    resource_ids=resource_ids,
                )
                info = staged_environment.path.lstat()
                actual_identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
                if actual_identity != captured["identity"] or stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                    raise InstallationExecutionError("provider_staging_identity_mismatch", "Refusing to remove a provider staging directory whose identity changed.")
                removed = environment_manager.rollback_staged(staged_environment)
                store.record_operation_step_result(
                    operation_id,
                    rollback_step,
                    result={"removed": removed, "directory_identity": list(actual_identity)},
                )
            except Exception as rollback_error:
                try:
                    current = store.read_state()
                    journal = next(item for item in current["operations"] if item["operation_id"] == operation_id)
                    rollback = next(item for item in journal["steps"] if item["step_id"] == rollback_step)
                    if rollback["status"] == "intent":
                        store.record_operation_step_result(
                            operation_id,
                            rollback_step,
                            status="failed",
                            result={"error_type": type(rollback_error).__name__},
                        )
                except Exception:
                    pass
                raise InstallationExecutionError(
                    "provider_staging_compensation_failed",
                    "Python provider staging failed and its exact operation-owned directory could not be removed.",
                ) from rollback_error
        try:
            current = store.read_state()
            journal = next(item for item in current["operations"] if item["operation_id"] == operation_id)
            for step_id in (stage_step, environment_step, wheel_step):
                if step_id == wheel_step and not wheel_intent_recorded:
                    continue
                step = next((item for item in journal["steps"] if item["step_id"] == step_id), None)
                if step is not None and step["status"] == "intent":
                    store.record_operation_step_result(
                        operation_id,
                        step_id,
                        status="failed",
                        result={"error_type": type(exc).__name__},                    )
                    current = store.read_state()
                    journal = next(item for item in current["operations"] if item["operation_id"] == operation_id)
        except Exception:
            pass
        if isinstance(exc, (InstallationExecutionError, PythonProviderEnvironmentError, PythonProviderWheelInstallationError, InstallationManagerStateError)):
            raise
        raise InstallationExecutionError(
            "python_provider_staging_failed",
            "The planned Python provider environment and wheel closure could not be staged.",
        ) from exc




def compensate_python_provider_staging_operation(
    store: InstallationManagerStateStore,
    operation_id: str,
    provider_installation_id: str,
    environment_manager: PythonProviderEnvironmentManager,
) -> bool:
    """Remove an exact journal-owned Python provider staging directory after restart."""
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(operation_id, str) or not operation_id:
        raise InstallationExecutionError("invalid_operation_id", "A non-empty operation id is required.")
    if not isinstance(provider_installation_id, str) or not provider_installation_id:
        raise InstallationExecutionError("invalid_provider_installation_id", "A non-empty provider installation id is required.")
    if not isinstance(environment_manager, PythonProviderEnvironmentManager):
        raise InstallationExecutionError("invalid_environment_manager", "A PythonProviderEnvironmentManager is required.")

    state = store.read_state()
    operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
    if (
        operation is None
        or operation["operation_type"] not in {"install", "update"}
        or operation["phase"] not in {"applying", "compensating"}
        or operation["commit_marker"] is not False
    ):
        raise InstallationExecutionError("operation_not_compensatable", "Provider staging compensation requires an applying or compensating uncommitted install.")

    providers = operation["plan_snapshot"].get("proposed_provider_installations")
    matches = [
        item for item in providers
        if isinstance(item, dict) and item.get("installation_id") == provider_installation_id
    ] if isinstance(providers, list) else []
    if len(matches) != 1 or matches[0].get("kind") != "python-runtime":
        raise InstallationExecutionError("provider_plan_not_found", "The provider installation is not uniquely present in the journaled install plan.")

    prefix = f"python_provider_{provider_installation_id}"
    stage_step_id = f"{prefix}_staging"
    compensation_step_id = f"{prefix}_staging_compensation"
    steps = {item["step_id"]: item for item in operation["steps"]}
    stage_step = steps.get(stage_step_id)
    if stage_step is None or stage_step["status"] != "completed":
        raise InstallationExecutionError("provider_staging_identity_not_journaled", "A completed provider staging identity is required; an unresolved staging directory will not be removed.")
    result = stage_step["result"]
    location = result.get("location")
    identity_value = result.get("directory_identity")
    recorded_root = result.get("managed_root")
    expected_location = f".staging/{operation_id}--{provider_installation_id}"
    if location != expected_location:
        raise InstallationExecutionError("invalid_provider_staging_location", "The journaled provider staging location does not match its operation-owned path.")
    if (
        not isinstance(identity_value, list)
        or len(identity_value) != 3
        or any(type(value) is not int for value in identity_value)
    ):
        raise InstallationExecutionError("provider_identity_not_journaled", "The provider staging directory identity is missing or invalid.")
    if not isinstance(recorded_root, str) or not recorded_root or not Path(recorded_root).is_absolute():
        raise InstallationExecutionError("provider_root_not_journaled", "The provider environment root is unavailable for safe restart compensation.")
    root = environment_manager.root.expanduser().absolute()
    if root != Path(recorded_root):
        raise InstallationExecutionError("provider_root_mismatch", "The environment manager root differs from the journaled provider root.")

    current_step = steps.get(compensation_step_id)
    if current_step is not None and current_step["status"] == "compensated":
        return True
    if current_step is None:
        if operation["phase"] == "applying":
            store.transition_operation(operation_id, "compensating", outcome="python_provider_staging_compensation")
        store.record_operation_step_intent(
            operation_id,
            step_id=compensation_step_id,
            action="remove_operation_owned_python_provider_staging_directory",
            resource_ids=[provider_installation_id],
        )

    staging_root = root / ".staging"
    try:
        root_info = root.lstat()
        staging_info = staging_root.lstat()
    except OSError as exc:
        raise InstallationExecutionError("provider_staging_root_unavailable", "The provider staging root is unavailable.") from exc
    if (
        stat.S_ISLNK(root_info.st_mode) or not stat.S_ISDIR(root_info.st_mode)
        or stat.S_ISLNK(staging_info.st_mode) or not stat.S_ISDIR(staging_info.st_mode)
    ):
        raise InstallationExecutionError("unsafe_provider_staging_root", "The provider staging root must contain only real directories.")

    target = root / location
    try:
        info = target.lstat()
    except FileNotFoundError:
        info = None
    except OSError as exc:
        raise InstallationExecutionError("provider_staging_unavailable", "The provider staging target could not be inspected.") from exc
    if info is not None:
        identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode) or identity != tuple(identity_value):
            raise InstallationExecutionError("provider_staging_identity_mismatch", "The staging target is not the exact directory owned by this operation.")
        try:
            shutil.rmtree(target)
        except OSError as exc:
            raise InstallationExecutionError("provider_staging_compensation_failed", "The operation-owned provider staging directory could not be removed.") from exc

    store.record_operation_step_result(
        operation_id,
        compensation_step_id,
        result={"location": location, "directory_removed": info is not None, "directory_identity": identity_value},
        status="compensated",
    )
    return True




def compensate_python_provider_publication_operation(
    store: InstallationManagerStateStore,
    operation_id: str,
    provider_installation_id: str,
    environment_manager: PythonProviderEnvironmentManager,
) -> bool:
    """Remove an exact journal-owned published Python provider environment after restart."""
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(operation_id, str) or not operation_id:
        raise InstallationExecutionError("invalid_operation_id", "A non-empty operation id is required.")
    if not isinstance(provider_installation_id, str) or not provider_installation_id:
        raise InstallationExecutionError("invalid_provider_installation_id", "A non-empty provider installation id is required.")
    if not isinstance(environment_manager, PythonProviderEnvironmentManager):
        raise InstallationExecutionError("invalid_environment_manager", "A PythonProviderEnvironmentManager is required.")

    state = store.read_state()
    operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
    if (
        operation is None
        or operation["operation_type"] not in {"install", "update"}
        or operation["phase"] not in {"applying", "compensating"}
        or operation["commit_marker"] is not False
    ):
        raise InstallationExecutionError("operation_not_compensatable", "Published provider compensation requires an applying or compensating uncommitted install.")

    providers = operation["plan_snapshot"].get("proposed_provider_installations")
    matches = [
        item for item in providers
        if isinstance(item, dict) and item.get("installation_id") == provider_installation_id
    ] if isinstance(providers, list) else []
    if len(matches) != 1 or matches[0].get("kind") != "python-runtime":
        raise InstallationExecutionError("provider_plan_not_found", "The provider installation is not uniquely present in the journaled install plan.")
    provider = matches[0]
    location_id = provider.get("location_id")
    provider_version = provider.get("provider_version")
    if not isinstance(location_id, str) or not location_id or not isinstance(provider_version, str) or not provider_version:
        raise InstallationExecutionError("invalid_provider_plan", "The planned provider location and version are required.")

    prefix = f"python_provider_{provider_installation_id}"
    stage_step = next((item for item in operation["steps"] if item["step_id"] == f"{prefix}_staging"), None)
    publish_step = next((item for item in operation["steps"] if item["step_id"] == f"{prefix}_publish"), None)
    if stage_step is None or stage_step["status"] != "completed":
        raise InstallationExecutionError("provider_staging_identity_not_journaled", "The original provider staging identity is required for publication compensation.")
    if publish_step is None or publish_step["status"] != "completed":
        raise InstallationExecutionError("provider_publication_not_journaled", "A completed publication result is required; an ambiguous publication is preserved for separate recovery.")
    stage_result = stage_step["result"]
    publish_result = publish_step["result"]
    identity_value = publish_result.get("directory_identity")
    location = publish_result.get("location")
    lock_digest = publish_result.get("lock_digest")
    recorded_root = stage_result.get("managed_root")
    if location != f"providers/{location_id}" or not isinstance(recorded_root, str) or not Path(recorded_root).is_absolute():
        raise InstallationExecutionError("invalid_provider_publication_location", "The published provider location or manager root is invalid.")
    if (
        not isinstance(identity_value, list)
        or len(identity_value) != 3
        or any(type(value) is not int for value in identity_value)
    ):
        raise InstallationExecutionError("provider_identity_not_journaled", "The published provider directory identity is missing or invalid.")
    if not isinstance(lock_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", lock_digest):
        raise InstallationExecutionError("provider_lock_digest_not_journaled", "The published provider lock digest is missing or invalid.")

    root = environment_manager.root.expanduser().absolute()
    if root != Path(recorded_root):
        raise InstallationExecutionError("provider_root_mismatch", "The environment manager root differs from the journaled provider root.")
    compensation_step_id = f"{prefix}_publication_compensation"
    current_step = next((item for item in operation["steps"] if item["step_id"] == compensation_step_id), None)
    if current_step is not None and current_step["status"] == "compensated":
        return True
    if current_step is None:
        if operation["phase"] == "applying":
            store.transition_operation(operation_id, "compensating", outcome="python_provider_publication_compensation")
        store.record_operation_step_intent(
            operation_id,
            step_id=compensation_step_id,
            action="remove_operation_owned_published_python_provider_environment",
            resource_ids=[provider_installation_id],
        )

    target = environment_manager.environment_path_for(location_id)
    try:
        root_info = root.lstat()
        providers_root = root / "providers"
        providers_info = providers_root.lstat()
    except OSError as exc:
        raise InstallationExecutionError("provider_publication_root_unavailable", "The published provider root is unavailable.") from exc
    if (
        stat.S_ISLNK(root_info.st_mode) or not stat.S_ISDIR(root_info.st_mode)
        or stat.S_ISLNK(providers_info.st_mode) or not stat.S_ISDIR(providers_info.st_mode)
    ):
        raise InstallationExecutionError("unsafe_provider_publication_root", "The published provider root must contain only real directories.")

    try:
        info = target.lstat()
    except FileNotFoundError:
        info = None
    except OSError as exc:
        raise InstallationExecutionError("provider_publication_unavailable", "The published provider target could not be inspected.") from exc
    removed = False
    if info is not None:
        identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode) or identity != tuple(identity_value):
            raise InstallationExecutionError("provider_publication_identity_mismatch", "The published target is not the exact directory owned by this operation.")
        published = PublishedPythonEnvironment(
            provider_installation_id=provider_installation_id,
            operation_id=operation_id,
            location_id=location_id,
            provider_version=provider_version,
            path=target,
            lock_digest=lock_digest,
        )
        try:
            removed = environment_manager.rollback_published(published)
        except PythonProviderEnvironmentError as exc:
            raise InstallationExecutionError("provider_publication_compensation_failed", "The published provider environment failed its ownership-marker verification or could not be removed.") from exc

    store.record_operation_step_result(
        operation_id,
        compensation_step_id,
        result={"location": location, "directory_removed": removed, "directory_identity": identity_value},
        status="compensated",
    )
    return True





def compensate_package_replacement_operation(
    store: InstallationManagerStateStore,
    operation_id: str,
    *,
    managed_root: str | os.PathLike[str] | None = None,
) -> bool:
    """Restore the exact predecessor and remove only identity-verified update payloads."""
    state = store.read_state()
    operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
    if (
        operation is None or operation["operation_type"] != "update"
        or operation["phase"] not in {"applying", "compensating"}
        or operation["commit_marker"] is not False
    ):
        raise InstallationExecutionError("operation_not_compensatable", "Package replacement recovery requires an uncommitted update.")
    steps = {item["step_id"]: item for item in operation["steps"]}
    compensation_id = "replacement_package_compensation"
    current_step = steps.get(compensation_id)
    if current_step is not None and current_step["status"] == "compensated":
        return True
    if current_step is None:
        if operation["phase"] == "applying":
            store.transition_operation(operation_id, "compensating", outcome="package_replacement_compensation")
        store.record_operation_step_intent(
            operation_id, step_id=compensation_id,
            action="restore_predecessor_and_remove_replacement",
        )

    predecessor_step = steps.get("package_predecessor_identity")
    staging_step = steps.get("replacement_package_staging_directory")
    materialization_step = steps.get("replacement_package_payload_materialization")
    quarantine_step = steps.get("replacement_predecessor_quarantine")
    if predecessor_step is None or predecessor_step["status"] != "completed":
        raise InstallationExecutionError("replacement_predecessor_identity_missing", "The predecessor identity is unavailable; update recovery cannot safely proceed.")
    predecessor_result = predecessor_step["result"]
    root_value = predecessor_result.get("managed_root")
    package = operation["plan_snapshot"].get("package")
    if not isinstance(root_value, str) or not Path(root_value).is_absolute():
        raise InstallationExecutionError("managed_root_not_journaled", "The update managed root is unavailable.")
    root = Path(managed_root).expanduser().absolute() if managed_root is not None else Path(root_value)
    if root != Path(root_value):
        raise InstallationExecutionError("managed_root_mismatch", "The supplied managed root differs from the update journal.")
    if not isinstance(package, dict) or not isinstance(package.get("plugin_id"), str):
        raise InstallationExecutionError("invalid_package_target", "The update package identity is invalid.")
    predecessor_id = predecessor_result.get("directory_identity")
    if not isinstance(predecessor_id, list) or len(predecessor_id) != 3 or any(type(v) is not int for v in predecessor_id):
        raise InstallationExecutionError("replacement_predecessor_identity_missing", "The predecessor directory identity is invalid.")
    root_info = root.lstat()
    if stat.S_ISLNK(root_info.st_mode) or not stat.S_ISDIR(root_info.st_mode):
        raise InstallationExecutionError("unsafe_package_root", "The update managed root must be a real directory.")
    target = root / package["plugin_id"]
    target_info = None
    try:
        target_info = target.lstat()
    except FileNotFoundError:
        pass
    if target_info is not None and (stat.S_ISLNK(target_info.st_mode) or not stat.S_ISDIR(target_info.st_mode)):
        raise InstallationExecutionError("unsafe_replacement_target", "The update target is not a real directory.")
    target_identity = (
        (target_info.st_dev, target_info.st_ino, stat.S_IFMT(target_info.st_mode))
        if target_info is not None else None
    )
    replacement_id = None
    if materialization_step is not None and materialization_step["status"] == "completed":
        replacement_id = materialization_step["result"].get("directory_identity")
    elif staging_step is not None and staging_step["status"] == "completed":
        replacement_id = staging_step["result"].get("directory_identity")
    if replacement_id is not None and (
        not isinstance(replacement_id, list) or len(replacement_id) != 3
        or any(type(v) is not int for v in replacement_id)
    ):
        raise InstallationExecutionError("replacement_identity_not_journaled", "The replacement directory identity is invalid.")

    suffix = operation_id.removeprefix("op_")
    staging_location = f".bvrplugin-staging-op_{suffix}"
    quarantine_location = f".bvrplugin-quarantine-op_{suffix}"
    if staging_step is not None and staging_step["status"] == "completed":
        if staging_step["result"].get("location") != staging_location:
            raise InstallationExecutionError("replacement_staging_location_mismatch", "The staging location differs from the deterministic operation-owned path.")
    staging = root / staging_location
    quarantine = root / quarantine_location

    quarantine_info = None
    try:
        quarantine_info = quarantine.lstat()
    except FileNotFoundError:
        pass
    if quarantine_info is not None:
        qid = (quarantine_info.st_dev, quarantine_info.st_ino, stat.S_IFMT(quarantine_info.st_mode))
        if stat.S_ISLNK(quarantine_info.st_mode) or not stat.S_ISDIR(quarantine_info.st_mode) or qid != tuple(predecessor_id):
            raise InstallationExecutionError("replacement_quarantine_identity_mismatch", "The quarantine is not the exact predecessor directory.")
    if target_identity is not None and target_identity not in {tuple(predecessor_id), tuple(replacement_id) if replacement_id else None}:
        raise InstallationExecutionError("replacement_target_identity_mismatch", "The canonical target is not owned by this update or its predecessor.")

    if replacement_id is not None and target_identity == tuple(replacement_id):
        shutil.rmtree(target)
        target_identity = None
    if quarantine_info is not None:
        if target_identity is not None:
            raise InstallationExecutionError("replacement_restore_target_occupied", "Cannot restore the predecessor because the canonical target is occupied.")
        os.rename(quarantine, target)
        target_identity = tuple(predecessor_id)
    elif target_identity is None:
        raise InstallationExecutionError("replacement_predecessor_missing", "Neither the canonical target nor quarantine contains the predecessor.")
    elif target_identity != tuple(predecessor_id):
        raise InstallationExecutionError("replacement_restore_identity_mismatch", "The restored package does not match the predecessor identity.")

    staging_info = None
    try:
        staging_info = staging.lstat()
    except FileNotFoundError:
        pass
    if staging_info is not None:
        sid = (staging_info.st_dev, staging_info.st_ino, stat.S_IFMT(staging_info.st_mode))
        if stat.S_ISLNK(staging_info.st_mode) or not stat.S_ISDIR(staging_info.st_mode) or replacement_id is None or sid != tuple(replacement_id):
            raise InstallationExecutionError("replacement_staging_identity_mismatch", "The staging directory is not the exact replacement owned by this update.")
        shutil.rmtree(staging)

    store.record_operation_step_result(
        operation_id, compensation_id,
        result={"plugin_id": package["plugin_id"], "predecessor_restored": True, "replacement_removed": True},
        status="compensated",
    )
    return True

def recover_precommit_package_install_operation(
    store: InstallationManagerStateStore,
    operation_id: str,
    environment_manager: PythonProviderEnvironmentManager,
    *,
    managed_root: str | os.PathLike[str] | None = None,
    service_archive_manager: ServiceArchiveEnvironmentManager | None = None,
) -> bool:
    """Resume safe compensation for one interrupted, uncommitted package install."""
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(operation_id, str) or not operation_id:
        raise InstallationExecutionError("invalid_operation_id", "A non-empty operation id is required.")
    if not isinstance(environment_manager, PythonProviderEnvironmentManager):
        raise InstallationExecutionError("invalid_environment_manager", "A PythonProviderEnvironmentManager is required.")

    state = store.read_state()
    operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
    if (
        operation is None
        or operation["operation_type"] not in {"install", "update"}
        or operation["phase"] not in {"applying", "compensating"}
        or operation["commit_marker"] is not False
    ):
        raise InstallationExecutionError("operation_not_compensatable", "Pre-commit recovery requires an applying or compensating uncommitted install.")

    archive_manager = service_archive_manager or ServiceArchiveEnvironmentManager()
    steps = {item["step_id"]: item for item in operation["steps"]}
    # An unresolved provider publication intent may represent a completed rename.
    # Until its ownership marker can be reconciled, stop before deleting anything.
    providers = operation["plan_snapshot"].get("proposed_provider_installations")
    provider_ids = [
        item.get("installation_id") for item in providers
        if isinstance(item, dict) and item.get("kind") == "python-runtime"
    ] if isinstance(providers, list) else []
    service_archive_ids = [
        item.get("installation_id") for item in providers
        if isinstance(item, dict) and item.get("kind") == "service"
        and isinstance(item.get("provisioning"), dict)
        and item["provisioning"].get("strategy") == "managed-service-archive"
    ] if isinstance(providers, list) else []
    is_update = operation["operation_type"] == "update"
    package_staging = steps.get("replacement_package_staging_directory" if is_update else "package_staging_directory")
    package_publication = steps.get("replacement_package_directory_publication" if is_update else "package_directory_publication")
    if package_staging is not None and package_staging["status"] == "intent":
        raise InstallationExecutionError("package_staging_recovery_ambiguous", "The package staging intent has no durable identity; no operation resources were removed.")
    for provider_id in provider_ids:
        publish = steps.get(f"python_provider_{provider_id}_publish")
        staging = steps.get(f"python_provider_{provider_id}_staging")
        if publish is not None and publish["status"] == "intent":
            raise InstallationExecutionError("provider_publication_recovery_ambiguous", "A provider publication intent has no durable result; no operation resources were removed.")
        if staging is not None and staging["status"] == "intent":
            raise InstallationExecutionError("provider_staging_recovery_ambiguous", "A provider staging intent has no durable identity; no operation resources were removed.")
    for provider_id in service_archive_ids:
        publish = steps.get(f"service_provider_{provider_id}_publish")
        staging = steps.get(f"service_provider_{provider_id}_staging")
        if publish is not None and publish["status"] == "intent":
            raise InstallationExecutionError("service_archive_publication_recovery_ambiguous", "A Service archive publication intent has no durable result; no operation resources were removed.")
        if staging is not None and staging["status"] == "intent":
            raise InstallationExecutionError("service_archive_staging_recovery_ambiguous", "A Service archive staging intent has no durable identity; no operation resources were removed.")
        archive_step = steps.get(f"service_provider_{provider_id}_archive")
        if archive_step is not None and archive_step["status"] == "intent" and staging is not None and staging["status"] == "completed":
            store.record_operation_step_result(
                operation_id, archive_step["step_id"], status="failed",
                result={"reason": "precommit_compensation"},
            )

    if operation["phase"] == "applying":
        store.transition_operation(operation_id, "compensating", outcome="precommit_install_recovery")

    # Package-payload provider verification has no independent side effect.
    # Resolve an interrupted intent as failed before removing its owning package.
    package_payload_ids = [
        item.get("installation_id") for item in providers
        if isinstance(item, dict)
        and item.get("kind") == "integration"
        and isinstance(item.get("provisioning"), dict)
        and item["provisioning"].get("strategy") == "package-payload"
    ] if isinstance(providers, list) else []
    for provider_id in package_payload_ids:
        latest = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation_id)
        step = next(
            (item for item in latest["steps"] if item["step_id"] == f"package_payload_provider_{provider_id}_verification"),
            None,
        )
        if step is not None and step["status"] == "intent":
            store.record_operation_step_result(
                operation_id,
                step["step_id"],
                status="failed",
                result={"reason": "precommit_compensation"},
            )

    # Generated files are additive and operation-owned; undo them before package/provider rollback.
    generated_reconciliations = operation["plan_snapshot"].get("generated_service_file_reconciliations", [])
    if generated_reconciliations:
        compensate_update_generated_service_files_operation(store, operation_id, archive_manager)

    # Reverse publication order: package payload, then newly published providers.
    if is_update:
        if package_staging is not None and package_staging["status"] == "completed":
            compensate_package_replacement_operation(store, operation_id, managed_root=managed_root)
    elif (
        package_staging is not None
        and package_staging["status"] == "completed"
        and package_publication is not None
        and package_publication["status"] in {"intent", "completed"}
    ):
        compensate_package_install_publication_operation(store, operation_id, managed_root=managed_root)
    for provider_id in reversed(provider_ids):
        publish = next((item for item in store.read_state()["operations"] if item["operation_id"] == operation_id), None)
        provider_steps = {item["step_id"]: item for item in publish["steps"]}
        provider_publish = provider_steps.get(f"python_provider_{provider_id}_publish")
        if provider_publish is not None and provider_publish["status"] == "completed":
            compensate_python_provider_publication_operation(
                store, operation_id, provider_id, environment_manager
            )

    for provider_id in reversed(service_archive_ids):
        latest = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation_id)
        service_steps = {item["step_id"]: item for item in latest["steps"]}
        service_publish = service_steps.get(f"service_provider_{provider_id}_publish")
        if service_publish is not None and service_publish["status"] == "completed":
            compensate_service_archive_publication_operation(store, operation_id, provider_id, archive_manager)

    # Remove remaining staging directories after all published resources have
    # either been compensated or were never published.
    for provider_id in reversed(provider_ids):
        provider_steps = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation_id)["steps"]
        provider_stage = next((item for item in provider_steps if item["step_id"] == f"python_provider_{provider_id}_staging"), None)
        if provider_stage is not None and provider_stage["status"] == "completed":
            compensate_python_provider_staging_operation(
                store, operation_id, provider_id, environment_manager
            )
    for provider_id in reversed(service_archive_ids):
        service_steps = {item["step_id"]: item for item in next(item for item in store.read_state()["operations"] if item["operation_id"] == operation_id)["steps"]}
        service_stage = service_steps.get(f"service_provider_{provider_id}_staging")
        if service_stage is not None and service_stage["status"] == "completed":
            compensate_service_archive_staging_operation(store, operation_id, provider_id, archive_manager)
    package_steps = {item["step_id"]: item for item in next(item for item in store.read_state()["operations"] if item["operation_id"] == operation_id)["steps"]}
    package_stage = package_steps.get("package_staging_directory")
    if not is_update and package_stage is not None and package_stage["status"] == "completed":
        compensate_package_install_staging_operation(store, operation_id, managed_root=managed_root)

    latest = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation_id)
    unresolved = [item["step_id"] for item in latest["steps"] if item["status"] == "intent"]
    if unresolved:
        raise InstallationExecutionError("operation_recovery_incomplete", "Pre-commit recovery left unresolved journal intents: " + ", ".join(unresolved))
    store.transition_operation(operation_id, "failed", outcome="precommit_install_compensated")
    return True



def stage_service_archive_provider_installation_operation(
    store: InstallationManagerStateStore, plan: Mapping[str, Any],
    provider_installation_id: str, archive_manager: ServiceArchiveEnvironmentManager,
) -> StagedServiceArchive:
    """Download, hash-check and extract one archive-backed Service into journaled staging."""
    body, digest = _plan_body(plan)
    operation_id = operation_id_for_plan(plan)
    operation = next((x for x in store.read_state()["operations"] if x["operation_id"] == operation_id), None)
    if operation is None or operation["phase"] != "applying" or operation["commit_marker"] or operation["plan_digest"] != digest or operation["plan_snapshot"] != body:
        raise InstallationExecutionError("operation_not_applying", "The exact journaled install operation must be applying before Service archive staging.")
    proposals = body.get("proposed_provider_installations")
    matches = [x for x in proposals if isinstance(x, dict) and x.get("installation_id") == provider_installation_id] if isinstance(proposals, list) else []
    if len(matches) != 1:
        raise InstallationExecutionError("provider_plan_not_found", "The Service archive provider is not uniquely present in the install plan.")
    provider = matches[0]
    provisioning = provider.get("provisioning")
    archive = provisioning.get("archive") if isinstance(provisioning, dict) else None
    if provider.get("kind") != "service" or not isinstance(provisioning, dict) or provisioning.get("strategy") != "managed-service-archive" or not isinstance(archive, dict):
        raise InstallationExecutionError("unsupported_provider_strategy", "The provider is not an archive-backed Service.")
    prefix = f"service_provider_{provider_installation_id}"
    stage_step, archive_step = f"{prefix}_staging", f"{prefix}_archive"
    store.record_operation_step_intent(operation_id, step_id=stage_step, action="create_service_archive_staging_directory", resource_ids=[provider_installation_id], compensation={"action": "remove_operation_owned_service_archive_staging_directory", "identity_required": True})
    store.record_operation_step_intent(operation_id, step_id=archive_step, action="download_verify_and_extract_service_archive", resource_ids=[provider_installation_id], compensation={"action": "remove_operation_owned_service_archive_staging_directory", "identity_step": stage_step})
    captured = {}
    def persist(path: Path, identity: tuple[int, int, int]) -> None:
        captured["identity"] = identity
        store.record_operation_step_result(operation_id, stage_step, result={
            "provider_installation_id": provider_installation_id,
            "location": path.relative_to(archive_manager.root).as_posix(),
            "managed_root": str(archive_manager.root),
            "directory_identity": list(identity),
        })
    try:
        staged = archive_manager.stage(
            provider_installation_id=provider_installation_id, provider_id=provider["provider_id"],
            provider_version=provider["provider_version"], operation_id=operation_id,
            location_id=provider["location_id"], archive=archive, on_staging_created=persist,
        )
        if staged.directory_identity != captured.get("identity"):
            raise InstallationExecutionError("service_archive_staging_identity_mismatch", "The staged Service archive differs from its journaled identity.")
        store.record_operation_step_result(operation_id, archive_step, result={
            "provider_installation_id": provider_installation_id, "sha256": staged.archive.sha256,
            "source_bytes": staged.archive.source_bytes, "revision": staged.revision,
        })
        return staged
    except Exception as exc:
        try:
            latest = next(x for x in store.read_state()["operations"] if x["operation_id"] == operation_id)
            steps = {x["step_id"]: x for x in latest["steps"]}
            for step_id in (archive_step, stage_step):
                if steps.get(step_id, {}).get("status") == "intent":
                    store.record_operation_step_result(operation_id, step_id, status="failed", result={"error_type": type(exc).__name__})
        except Exception:
            pass
        if isinstance(exc, (InstallationExecutionError, ServiceArchiveEnvironmentError, InstallationManagerStateError)):
            raise
        raise InstallationExecutionError("service_archive_staging_failed", "Pinned Service source archive could not be staged.") from exc


def publish_service_archive_provider_installation_operation(
    store: InstallationManagerStateStore, plan: Mapping[str, Any],
    staged: StagedServiceArchive, archive_manager: ServiceArchiveEnvironmentManager,
) -> PublishedServiceArchive:
    """Atomically publish a staged Service source archive and journal its identity."""
    body, digest = _plan_body(plan)
    operation_id = operation_id_for_plan(plan)
    operation = next((x for x in store.read_state()["operations"] if x["operation_id"] == operation_id), None)
    if operation is None or operation["phase"] != "applying" or operation["commit_marker"] or operation["plan_digest"] != digest or operation["plan_snapshot"] != body:
        raise InstallationExecutionError("operation_not_applying", "The exact journaled install operation must be applying before Service archive publication.")
    proposal = next((x for x in body.get("proposed_provider_installations", []) if x.get("installation_id") == staged.provider_installation_id), None)
    if (
        proposal is None or proposal.get("kind") != "service"
        or proposal.get("provider_id") != staged.provider_id
        or proposal.get("provider_version") != staged.provider_version
        or proposal.get("location_id") != staged.location_id
        or proposal.get("provisioning", {}).get("archive", {}).get("revision") != staged.revision
        or proposal.get("provisioning", {}).get("archive", {}).get("sha256") != staged.archive.sha256
    ):
        raise InstallationExecutionError("service_archive_provider_mismatch", "Staged Service archive does not match the immutable provider plan.")
    prefix = f"service_provider_{staged.provider_installation_id}"
    steps = {x["step_id"]: x for x in operation["steps"]}
    stage_step = steps.get(f"{prefix}_staging")
    if stage_step is None or stage_step["status"] != "completed" or stage_step["result"].get("directory_identity") != list(staged.directory_identity):
        raise InstallationExecutionError("service_archive_stage_not_journaled", "The Service archive staging identity must be journaled before publication.")
    publish_step = f"{prefix}_publish"
    store.record_operation_step_intent(operation_id, step_id=publish_step, action="publish_managed_service_source_archive", resource_ids=[staged.provider_installation_id], compensation={"action": "remove_operation_owned_published_service_archive", "identity_step": f"{prefix}_staging"})
    try:
        published = archive_manager.publish(staged)
        store.record_operation_step_result(operation_id, publish_step, result={
            "provider_installation_id": staged.provider_installation_id,
            "location": published.path.relative_to(archive_manager.root).as_posix(),
            "directory_identity": list(published.directory_identity),
            "sha256": published.sha256, "revision": published.revision,
        })
        return published
    except Exception as exc:
        # If atomic publication did not happen, the original staged directory
        # is still present and can be safely compensated. Otherwise leave the
        # intent unresolved for restart recovery rather than guessing ownership.
        stage_exists = False
        target_exists = False
        try:
            info = staged.archive.path.lstat()
            stage_exists = (
                (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)) == staged.directory_identity
                and stat.S_ISDIR(info.st_mode) and not stat.S_ISLNK(info.st_mode)
            )
        except OSError:
            pass
        target = archive_manager.root / "providers" / Path(*staged.location_id.split("/"))
        try:
            target.lstat()
            target_exists = True
        except FileNotFoundError:
            target_exists = False
        except OSError:
            target_exists = True
        if stage_exists and not target_exists:
            try:
                store.record_operation_step_result(
                    operation_id, publish_step, status="failed",
                    result={"error_type": type(exc).__name__},
                )
            except Exception:
                pass
        if isinstance(exc, (InstallationExecutionError, ServiceArchiveEnvironmentError, InstallationManagerStateError)):
            raise
        raise InstallationExecutionError("service_archive_publication_failed", "Staged Service source archive could not be published.") from exc


def compensate_service_archive_staging_operation(
    store: InstallationManagerStateStore, operation_id: str, provider_id: str,
    archive_manager: ServiceArchiveEnvironmentManager,
) -> bool:
    operation = next((x for x in store.read_state()["operations"] if x["operation_id"] == operation_id), None)
    if operation is None or operation["phase"] not in {"applying", "compensating"} or operation["commit_marker"]:
        raise InstallationExecutionError("operation_not_compensatable", "Service archive staging compensation requires an uncommitted install.")
    prefix = f"service_provider_{provider_id}"
    steps = {x["step_id"]: x for x in operation["steps"]}
    stage = steps.get(f"{prefix}_staging")
    if stage is None or stage["status"] != "completed":
        raise InstallationExecutionError("service_archive_staging_identity_not_journaled", "A completed Service staging identity is required.")
    result = stage["result"]
    identity = result.get("directory_identity")
    if result.get("managed_root") != str(archive_manager.root) or not isinstance(identity, list) or len(identity) != 3:
        raise InstallationExecutionError("service_archive_staging_identity_invalid", "Journaled Service staging identity is invalid.")
    compensation = f"{prefix}_staging_compensation"
    current = steps.get(compensation)
    if current is not None and current["status"] == "compensated":
        return True
    if operation["phase"] == "applying":
        store.transition_operation(operation_id, "compensating", outcome="service_archive_staging_compensation")
    if current is None:
        store.record_operation_step_intent(operation_id, step_id=compensation, action="remove_operation_owned_service_archive_staging_directory", resource_ids=[provider_id])
    archive_manager.rollback_staging_identity(operation_id=operation_id, provider_installation_id=provider_id, directory_identity=tuple(identity))
    store.record_operation_step_result(operation_id, compensation, result={"removed": True}, status="compensated")
    return True


def compensate_service_archive_publication_operation(
    store: InstallationManagerStateStore, operation_id: str, provider_id: str,
    archive_manager: ServiceArchiveEnvironmentManager,
) -> bool:
    operation = next((x for x in store.read_state()["operations"] if x["operation_id"] == operation_id), None)
    if operation is None or operation["phase"] not in {"applying", "compensating"} or operation["commit_marker"]:
        raise InstallationExecutionError("operation_not_compensatable", "Service archive publication compensation requires an uncommitted install.")
    prefix = f"service_provider_{provider_id}"
    steps = {x["step_id"]: x for x in operation["steps"]}
    published = steps.get(f"{prefix}_publish")
    if published is None or published["status"] != "completed":
        raise InstallationExecutionError("service_archive_publication_not_journaled", "A completed Service publication identity is required.")
    proposal = next((x for x in operation["plan_snapshot"].get("proposed_provider_installations", []) if x.get("installation_id") == provider_id), None)
    if proposal is None:
        raise InstallationExecutionError("service_archive_provider_missing", "Service archive provider proposal is missing.")
    result = published["result"]
    identity = result.get("directory_identity")
    archive = proposal.get("provisioning", {}).get("archive", {})
    if not isinstance(identity, list) or len(identity) != 3:
        raise InstallationExecutionError("service_archive_publication_identity_invalid", "Journaled Service publication identity is invalid.")
    compensation = f"{prefix}_publication_compensation"
    current = steps.get(compensation)
    if current is not None and current["status"] == "compensated":
        return True
    if operation["phase"] == "applying":
        store.transition_operation(operation_id, "compensating", outcome="service_archive_publication_compensation")
    if current is None:
        store.record_operation_step_intent(operation_id, step_id=compensation, action="remove_operation_owned_published_service_archive", resource_ids=[provider_id])
    archive_manager.remove_published_identity(
        provider_installation_id=provider_id, provider_id=proposal["provider_id"],
        provider_version=proposal["provider_version"], operation_id=operation_id,
        location_id=proposal["location_id"], revision=archive["revision"],
        sha256=archive["sha256"], directory_identity=tuple(identity),
    )
    store.record_operation_step_result(operation_id, compensation, result={"removed": True}, status="compensated")
    return True


def verify_package_payload_provider_installation_operation(
    store: InstallationManagerStateStore,
    plan: Mapping[str, Any],
    published_package: PublishedPackageInstallation,
    provider_installation_id: str,
) -> PublishedPackagePayloadProviderInstallation:
    """Journal that a package-owned Integration or Service is published.

    No package-authored code is imported or executed. The package directory is
    already atomically published by the package installer; this step binds the
    provider graph record to that exact directory identity.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(published_package, PublishedPackageInstallation):
        raise InstallationExecutionError("invalid_published_package", "A published package handle is required.")
    body, digest = _plan_body(plan)
    if body.get("operation_type") not in {"install", "update"} or body.get("executable") is not True:
        raise InstallationExecutionError("unsupported_operation", "Only executable package install or update plans can verify package-owned providers.")
    operation_id = operation_id_for_plan(plan)
    state = store.read_state()
    operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
    if (
        operation is None or operation["phase"] != "applying" or operation["commit_marker"]
        or operation["plan_digest"] != digest or operation["plan_snapshot"] != body
    ):
        raise InstallationExecutionError("operation_not_applying", "The exact journaled install operation must be applying before package-payload provider verification.")

    package = body.get("package")
    if (
        not isinstance(package, dict)
        or published_package.plugin_id != package.get("plugin_id")
        or published_package.plugin_version != package.get("version")
        or not published_package.handle.published
    ):
        raise InstallationExecutionError("package_plan_mismatch", "The published package does not match the immutable install plan.")
    proposals = body.get("proposed_provider_installations")
    matches = [
        item for item in proposals
        if isinstance(item, dict) and item.get("installation_id") == provider_installation_id
    ] if isinstance(proposals, list) else []
    if len(matches) != 1:
        raise InstallationExecutionError("provider_plan_not_found", "The package-payload provider is not uniquely present in the install plan.")
    proposal = matches[0]
    provisioning = proposal.get("provisioning")
    supplier = proposal.get("supplier")
    expected_strategy = {
        "integration": "package-payload",
        "service": "managed-service",
    }.get(proposal.get("kind"))
    expected_location = (
        f"packages/{published_package.plugin_id}"
        if proposal.get("kind") == "integration"
        else f"services/{provider_installation_id}"
    )
    if (
        expected_strategy is None
        or not isinstance(provisioning, dict)
        or provisioning.get("strategy") != expected_strategy
        or not isinstance(supplier, dict)
        or supplier.get("plugin_id") != published_package.plugin_id
        or not isinstance(supplier.get("component_id"), str)
        or not supplier["component_id"]
        or proposal.get("provider_id") is None
        or proposal.get("provider_version") is None
        or proposal.get("location_id") != expected_location
    ):
        raise InstallationExecutionError("unsupported_provider_strategy", "Only package-owned Integration and managed Service providers supplied by this package can be verified here.")

    target = published_package.result.install_dir
    try:
        info = target.lstat()
    except OSError as exc:
        raise InstallationExecutionError("package_publication_unavailable", "Published package directory cannot be inspected for its provider.") from exc
    identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
    if (
        target != published_package.handle.install_dir
        or identity != published_package.directory_identity
        or stat.S_ISLNK(info.st_mode)
        or not stat.S_ISDIR(info.st_mode)
    ):
        raise InstallationExecutionError("package_publication_identity_mismatch", "Package-payload provider is not backed by the exact published package directory.")

    step_id = f"package_payload_provider_{provider_installation_id}_verification"
    result = {
        "provider_installation_id": provider_installation_id,
        "provider_id": proposal["provider_id"],
        "provider_version": proposal["provider_version"],
        "plugin_id": published_package.plugin_id,
        "component_id": supplier["component_id"],
        "package_directory_identity": list(identity),
    }
    steps = {item["step_id"]: item for item in operation["steps"]}
    existing = steps.get(step_id)
    if existing is None:
        store.record_operation_step_intent(
            operation_id,
            step_id=step_id,
            action="verify_package_payload_provider",
            resource_ids=[provider_installation_id],
            compensation=None,
        )
    elif existing["status"] == "completed":
        if existing["result"] != result:
            raise InstallationExecutionError("provider_verification_journal_mismatch", "Completed package-payload provider verification does not match the published package.")
    elif existing["status"] != "intent":
        raise InstallationExecutionError("provider_verification_journal_mismatch", "Package-payload provider verification is not recoverable from its current journal state.")
    if existing is None or existing["status"] == "intent":
        store.record_operation_step_result(operation_id, step_id, result=result)

    return PublishedPackagePayloadProviderInstallation(
        provider_installation_id=provider_installation_id,
        provider_id=proposal["provider_id"],
        provider_version=proposal["provider_version"],
        plugin_id=published_package.plugin_id,
        component_id=supplier["component_id"],
        package_directory_identity=identity,
        package=published_package,
    )



def commit_package_install_graph_operation(
    store: InstallationManagerStateStore,
    plan: Mapping[str, Any],
    published_package: PublishedPackageInstallation,
    published_providers: tuple[PublishedPythonProviderInstallation | PublishedPackagePayloadProviderInstallation | PublishedServiceArchive, ...] | list[PublishedPythonProviderInstallation | PublishedPackagePayloadProviderInstallation | PublishedServiceArchive] = (),
) -> dict[str, Any]:
    """Atomically commit a published package's provider graph and journal marker.

    This is the logical install commit point. It deliberately does not publish
    PluginRegistry entries or activate components; those remain post-commit work.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(published_package, PublishedPackageInstallation):
        raise InstallationExecutionError("invalid_published_package", "A published package installation is required.")
    if not isinstance(published_providers, (tuple, list)) or any(
        not isinstance(item, (PublishedPythonProviderInstallation, PublishedPackagePayloadProviderInstallation, PublishedServiceArchive))
        for item in published_providers
    ):
        raise InstallationExecutionError("invalid_published_providers", "Published provider handles are invalid.")

    body, digest = _plan_body(plan)
    if body.get("operation_type") != "install" or body.get("executable") is not True:        raise InstallationExecutionError("unsupported_operation", "Only executable package install plans can commit.")
    if canonical_plan_digest(body) != digest:
        raise InstallationExecutionError("invalid_plan_digest", "The install plan digest is invalid.")
    operation_id = operation_id_for_plan(plan)
    state = store.read_state()
    operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
    if (
        operation is None or operation["phase"] != "applying" or operation["commit_marker"]
        or operation["plan_digest"] != digest or operation["plan_snapshot"] != body
    ):
        raise InstallationExecutionError("operation_not_applying", "The exact journaled install operation must be applying before graph commit.")
    expected_graph_digest = body.get("manager_graph_snapshot_digest")
    if not isinstance(expected_graph_digest, str) or manager_graph_snapshot_digest(state) != expected_graph_digest:
        raise InstallationExecutionError("stale_graph_snapshot", "Manager dependency graph changed after this operation was planned.")

    package = body.get("package")
    if (
        not isinstance(package, dict)
        or published_package.plugin_id != package.get("plugin_id")
        or published_package.plugin_version != package.get("version")
        or published_package.handle.plugin_id != published_package.plugin_id
        or published_package.handle.plugin_version != published_package.plugin_version
        or not published_package.handle.published
    ):
        raise InstallationExecutionError("package_plan_mismatch", "The published package does not match the immutable install plan.")
    try:
        package_info = published_package.result.install_dir.lstat()
        package_identity = (package_info.st_dev, package_info.st_ino, stat.S_IFMT(package_info.st_mode))
    except OSError as exc:
        raise InstallationExecutionError("package_publication_unavailable", "Published package directory cannot be inspected.") from exc
    if (
        package_identity != published_package.directory_identity
        or stat.S_ISLNK(package_info.st_mode) or not stat.S_ISDIR(package_info.st_mode)
    ):
        raise InstallationExecutionError("package_publication_identity_mismatch", "Published package directory no longer has its exact operation-owned identity.")

    steps = {item["step_id"]: item for item in operation["steps"]}
    package_step = steps.get("package_directory_publication")
    if (
        package_step is None or package_step["status"] != "completed"
        or package_step["result"].get("plugin_id") != published_package.plugin_id
        or package_step["result"].get("plugin_version") != published_package.plugin_version
        or package_step["result"].get("directory_identity") != list(package_identity)
    ):
        raise InstallationExecutionError("package_publication_not_journaled", "The exact package publication must be completed in the journal before graph commit.")

    proposals = body.get("proposed_provider_installations")
    edges = body.get("proposed_consumer_edges")
    resource_proposals = body.get("proposed_resources")
    if not isinstance(proposals, list) or not isinstance(edges, list) or not isinstance(resource_proposals, list):
        raise InstallationExecutionError("invalid_install_plan_graph", "Install plan graph proposals are malformed.")
    published_by_id = {item.provider_installation_id: item for item in published_providers}
    if len(published_by_id) != len(published_providers):
        raise InstallationExecutionError("duplicate_published_provider", "A provider publication was supplied more than once.")
    proposal_ids = {item.get("installation_id") for item in proposals if isinstance(item, dict)}
    if len(proposal_ids) != len(proposals) or set(published_by_id) != proposal_ids:
        raise InstallationExecutionError("provider_publication_set_mismatch", "Every proposed provider must have exactly one published provider handle.")

    now = datetime.now(timezone.utc).isoformat()
    provider_records: list[dict[str, Any]] = []
    provider_resource_ids: dict[str, str] = {}
    for proposal in proposals:
        if not isinstance(proposal, dict):
            raise InstallationExecutionError("invalid_provider_plan", "Provider proposal is malformed.")
        installation_id = proposal.get("installation_id")
        published = published_by_id[installation_id]
        provisioning = proposal.get("provisioning")
        if not isinstance(provisioning, dict):
            raise InstallationExecutionError("invalid_provider_plan", "Provider provisioning metadata is malformed.")

        if proposal.get("kind") == "python-runtime" and provisioning.get("strategy") == "python-wheel-set":
            if not isinstance(published, PublishedPythonProviderInstallation):
                raise InstallationExecutionError("provider_publication_mismatch", "Python runtime proposal requires a published Python provider environment.")
            if (
                proposal.get("provider_id") != published.provider_id
                or proposal.get("provider_version") != published.provider_version
                or proposal.get("location_id") != published.environment.location_id
            ):
                raise InstallationExecutionError("provider_publication_mismatch", "Published provider identity does not match its immutable plan proposal.")
            publication_step = steps.get(f"python_provider_{installation_id}_publish")
            try:
                info = published.environment.path.lstat()
                live_identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
            except OSError as exc:
                raise InstallationExecutionError("provider_publication_unavailable", "Published provider environment cannot be inspected.") from exc
            if (
                live_identity != published.directory_identity
                or stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode)
                or publication_step is None or publication_step["status"] != "completed"
                or publication_step["result"].get("provider_installation_id") != installation_id
                or publication_step["result"].get("directory_identity") != list(live_identity)
                or publication_step["result"].get("lock_digest") != published.environment.lock_digest
            ):
                raise InstallationExecutionError("provider_publication_identity_mismatch", "Published provider environment does not match its completed journal record.")
            matching_resources = [
                item for item in resource_proposals
                if isinstance(item, dict)
                and item.get("provider_installation_id") == installation_id
                and item.get("kind") == "python-environment"
            ]
            if len(matching_resources) != 1:
                raise InstallationExecutionError("provider_resource_mismatch", "Each Python runtime provider must have exactly one planned environment resource.")
            provider_resource_ids[installation_id] = matching_resources[0]["resource_id"]

        elif proposal.get("kind") == "service" and provisioning.get("strategy") == "managed-service-archive":
            if not isinstance(published, PublishedServiceArchive):
                raise InstallationExecutionError("provider_publication_mismatch", "Archive-backed Service proposal requires a published Service source archive.")
            if (
                proposal.get("provider_id") != published.provider_id
                or proposal.get("provider_version") != published.provider_version
                or proposal.get("location_id") != published.location_id
            ):
                raise InstallationExecutionError("provider_publication_mismatch", "Published Service archive identity does not match its immutable plan.")
            archive_declaration = provisioning.get("archive")
            if (
                not isinstance(archive_declaration, dict)
                or published.sha256 != archive_declaration.get("sha256")
                or published.revision != archive_declaration.get("revision")
            ):
                raise InstallationExecutionError("provider_publication_mismatch", "Published Service archive does not match its pinned source declaration.")
            publication_step = steps.get(f"service_provider_{installation_id}_publish")
            try:
                info = published.path.lstat()
                live_identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
            except OSError as exc:
                raise InstallationExecutionError("provider_publication_unavailable", "Published Service source cannot be inspected.") from exc
            if (
                live_identity != published.directory_identity
                or stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode)
                or publication_step is None or publication_step["status"] != "completed"
                or publication_step["result"].get("provider_installation_id") != installation_id
                or publication_step["result"].get("directory_identity") != list(live_identity)
                or publication_step["result"].get("sha256") != published.sha256
            ):
                raise InstallationExecutionError("provider_publication_identity_mismatch", "Published Service source does not match its completed journal record.")
            matching_resources = [
                item for item in resource_proposals
                if isinstance(item, dict) and item.get("provider_installation_id") == installation_id
                and item.get("kind") == "service-instance"
            ]
            if len(matching_resources) != 1:
                raise InstallationExecutionError("provider_resource_mismatch", "Archive-backed Service providers require exactly one Service instance resource.")
            provider_resource_ids[installation_id] = matching_resources[0]["resource_id"]

        elif (
            (proposal.get("kind") == "integration" and provisioning.get("strategy") == "package-payload")
            or (proposal.get("kind") == "service" and provisioning.get("strategy") == "managed-service")
        ):
            if not isinstance(published, PublishedPackagePayloadProviderInstallation):
                raise InstallationExecutionError("provider_publication_mismatch", "Package-owned Integration or managed Service proposal requires a verified package provider handle.")
            supplier = proposal.get("supplier")
            if (
                not isinstance(supplier, dict)
                or proposal.get("provider_id") != published.provider_id
                or proposal.get("provider_version") != published.provider_version
                or published.plugin_id != package["plugin_id"]
                or published.package is not published_package
                or published.component_id != supplier.get("component_id")
            ):
                raise InstallationExecutionError("provider_publication_mismatch", "Package-payload provider identity does not match its package and immutable plan.")
            verification_step = steps.get(f"package_payload_provider_{installation_id}_verification")
            try:
                info = published_package.result.install_dir.lstat()
                live_identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
            except OSError as exc:
                raise InstallationExecutionError("package_publication_unavailable", "Published package directory cannot be inspected for its provider.") from exc
            if (
                live_identity != published.package_directory_identity
                or stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode)
                or verification_step is None or verification_step["status"] != "completed"
                or verification_step["result"].get("provider_installation_id") != installation_id
                or verification_step["result"].get("package_directory_identity") != list(live_identity)
                or verification_step["result"].get("component_id") != published.component_id
            ):
                raise InstallationExecutionError("provider_publication_identity_mismatch", "Package-payload provider does not match its completed verification journal record.")
            matching_resources = [
                item for item in resource_proposals
                if isinstance(item, dict) and item.get("provider_installation_id") == installation_id
            ]
            if proposal.get("kind") == "integration":
                if matching_resources:
                    raise InstallationExecutionError("provider_resource_mismatch", "Package-payload Integration providers do not create a separate managed resource.")
            else:
                if len(matching_resources) != 1 or matching_resources[0].get("kind") != "service-instance":
                    raise InstallationExecutionError("provider_resource_mismatch", "Managed Service providers require exactly one planned Service instance resource.")
                provider_resource_ids[installation_id] = matching_resources[0]["resource_id"]

        else:
            raise InstallationExecutionError("unsupported_provider_strategy", "The package executor supports Python wheel-set, package-payload Integration, and managed Service providers.")

        provider_records.append({
            "installation_id": installation_id,
            "provider_id": proposal["provider_id"],
            "provider_version": proposal["provider_version"],
            "kind": proposal["kind"],
            "scope": proposal["scope"],
            "coexistence": proposal["coexistence"],
            "instances": proposal["instances"],
            "provisioning": proposal["provisioning"],
            "location_id": proposal["location_id"],
            "source": proposal["source"],
            "verification_status": "verified",
            "lifecycle_state": "installed",
            "created_at": now,
            "updated_at": now,
        })

    current_providers = {item["installation_id"]: item for item in state["providers"]}
    current_resources = {item["resource_id"] for item in state["resources"]}
    proposed_resource_ids = {item["resource_id"] for item in resource_proposals if isinstance(item, dict) and isinstance(item.get("resource_id"), str)}
    if len(proposed_resource_ids) != len(resource_proposals):
        raise InstallationExecutionError("invalid_install_plan_graph", "Managed resource proposals are malformed or duplicated.")
    for edge in edges:
        if not isinstance(edge, dict):
            raise InstallationExecutionError("invalid_install_plan_graph", "Consumer edge proposal is malformed.")
        installation_id = edge.get("provider_installation_id")
        proposed = next((item for item in provider_records if item["installation_id"] == installation_id), None)
        existing = current_providers.get(installation_id)
        provider_record = proposed or existing
        if provider_record is None or provider_record.get("provider_id") != edge.get("provider_id"):
            raise InstallationExecutionError("consumer_provider_unresolved", "A consumer edge does not resolve to a matching committed or newly published provider.")
        if edge.get("action") == "provision" and proposed is None:
            raise InstallationExecutionError("consumer_provider_unresolved", "A provision edge must resolve to a provider published by this operation.")
        resource_id = edge.get("resource_id")
        if resource_id is not None and resource_id not in proposed_resource_ids and resource_id not in current_resources:
            raise InstallationExecutionError("consumer_resource_unresolved", "A consumer edge references a resource absent from both the plan and committed graph.")
    consumer_records = []
    for edge in edges:
        consumer_records.append({
            "edge_id": edge["edge_id"],
            "consumer": edge["consumer"],
            "requirement_id": edge["requirement_id"],
            "provider_id": edge["provider_id"],
            "provider_installation_id": edge["provider_installation_id"],
            "resource_id": edge.get("resource_id"),
            "state": "committed",
        })

    resource_records = []
    for resource in resource_proposals:
        provider_id = resource.get("provider_installation_id")
        if provider_id not in published_by_id or provider_id not in provider_resource_ids:
            raise InstallationExecutionError("resource_provider_unresolved", "A proposed managed resource does not resolve to a newly published provider.")
        resource_records.append({
            "resource_id": resource["resource_id"],
            "kind": resource["kind"],
            "provider_installation_id": provider_id,
            "location_id": resource["location_id"],
            "data_location_id": resource.get("data_location_id"),
            "config_location_id": resource.get("config_location_id"),
            "retention_policy": resource.get("retention_policy", "remove_with_provider"),
            "cleanup_state": "none",
            "created_at": now,
            "updated_at": now,
        })

    existing_provider_ids = set(current_providers)
    existing_resource_ids = {item["resource_id"] for item in state["resources"]}
    existing_edge_ids = {item["edge_id"] for item in state["consumers"]}
    if (
        any(item["installation_id"] in existing_provider_ids for item in provider_records)
        or any(item["resource_id"] in existing_resource_ids for item in resource_records)
        or any(item["edge_id"] in existing_edge_ids for item in consumer_records)
    ):
        raise InstallationExecutionError("graph_identity_conflict", "Install plan graph identities already exist in manager state.")

    try:
        return store.commit_operation(
            operation_id,
            providers=provider_records,
            consumers=consumer_records,
            resources=resource_records,
            expected_graph_digest=expected_graph_digest,
            commit_step={
                "step_id": "manager_graph_commit",
                "action": "commit_manager_dependency_graph",
                "resource_ids": [],
                "status": "completed",
                "result": {
                    "provider_installation_ids": sorted(item["installation_id"] for item in provider_records),
                    "resource_ids": sorted(item["resource_id"] for item in resource_records),
                    "consumer_edge_ids": sorted(item["edge_id"] for item in consumer_records),
                },
                "compensation": None,
            },
        )
    except InstallationManagerStateError as exc:
        raise InstallationExecutionError(exc.code, str(exc)) from exc


def published_package_replacement_handle(
    staged_package: StagedPackageReplacement,
) -> PublishedPackageInstallation:
    """Bind a published replacement directory to the existing package handle shape."""
    if not isinstance(staged_package, StagedPackageReplacement) or not staged_package.published:
        raise InstallationExecutionError("invalid_staged_package", "A published staged package replacement is required.")
    try:
        info = staged_package.install_dir.lstat()
        identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
    except OSError as exc:
        raise InstallationExecutionError("package_publication_unavailable", "Published replacement directory cannot be inspected.") from exc
    if identity != staged_package.replacement_directory_identity or stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise InstallationExecutionError("package_publication_identity_mismatch", "Published replacement directory identity changed.")
    result = PackageInstallationResult(
        staged_package.plugin_id,
        staged_package.plugin_version,
        staged_package.install_dir,
        staged_package._staged.files,
    )
    return PublishedPackageInstallation(
        plugin_id=staged_package.plugin_id,
        plugin_version=staged_package.plugin_version,
        directory_identity=identity,
        result=result,
        handle=staged_package,
    )

def commit_package_update_graph_operation(
    store: InstallationManagerStateStore,
    plan: Mapping[str, Any],
    published_package: PublishedPackageInstallation,
    published_providers: tuple[PublishedPythonProviderInstallation | PublishedPackagePayloadProviderInstallation | PublishedServiceArchive, ...] | list[PublishedPythonProviderInstallation | PublishedPackagePayloadProviderInstallation | PublishedServiceArchive] = (),
) -> dict[str, Any]:
    """Atomically commit a published package's provider graph and journal marker.

    This is the update's logical commit point. It deliberately does not publish
    PluginRegistry entries or activate components; those remain post-commit work.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(published_package, PublishedPackageInstallation):
        raise InstallationExecutionError("invalid_published_package", "A published package installation is required.")
    if not isinstance(published_providers, (tuple, list)) or any(
        not isinstance(item, (PublishedPythonProviderInstallation, PublishedPackagePayloadProviderInstallation, PublishedServiceArchive))
        for item in published_providers
    ):
        raise InstallationExecutionError("invalid_published_providers", "Published provider handles are invalid.")

    body, digest = _plan_body(plan)
    if body.get("operation_type") != "update" or body.get("executable") is not True:        raise InstallationExecutionError("unsupported_operation", "Only executable package update plans can commit.")
    if canonical_plan_digest(body) != digest:
        raise InstallationExecutionError("invalid_plan_digest", "The install plan digest is invalid.")
    operation_id = operation_id_for_plan(plan)
    state = store.read_state()
    operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
    if (
        operation is None or operation["phase"] != "applying" or operation["commit_marker"]
        or operation["plan_digest"] != digest or operation["plan_snapshot"] != body
    ):
        raise InstallationExecutionError("operation_not_applying", "The exact journaled install operation must be applying before graph commit.")
    expected_graph_digest = body.get("manager_graph_snapshot_digest")
    if not isinstance(expected_graph_digest, str) or manager_graph_snapshot_digest(state) != expected_graph_digest:
        raise InstallationExecutionError("stale_graph_snapshot", "Manager dependency graph changed after this operation was planned.")

    package = body.get("package")
    if (
        not isinstance(package, dict)
        or published_package.plugin_id != package.get("plugin_id")
        or published_package.plugin_version != package.get("version")
        or published_package.handle.plugin_id != published_package.plugin_id
        or published_package.handle.plugin_version != published_package.plugin_version
        or not published_package.handle.published
    ):
        raise InstallationExecutionError("package_plan_mismatch", "The published package does not match the immutable install plan.")
    try:
        package_info = published_package.result.install_dir.lstat()
        package_identity = (package_info.st_dev, package_info.st_ino, stat.S_IFMT(package_info.st_mode))
    except OSError as exc:
        raise InstallationExecutionError("package_publication_unavailable", "Published package directory cannot be inspected.") from exc
    if (
        package_identity != published_package.directory_identity
        or stat.S_ISLNK(package_info.st_mode) or not stat.S_ISDIR(package_info.st_mode)
    ):
        raise InstallationExecutionError("package_publication_identity_mismatch", "Published package directory no longer has its exact operation-owned identity.")

    steps = {item["step_id"]: item for item in operation["steps"]}
    package_step = steps.get("replacement_package_directory_publication")
    if (
        package_step is None or package_step["status"] != "completed"
        or package_step["result"].get("plugin_id") != published_package.plugin_id
        or package_step["result"].get("plugin_version") != published_package.plugin_version
        or package_step["result"].get("directory_identity") != list(package_identity)
    ):
        raise InstallationExecutionError("package_publication_not_journaled", "The exact replacement package publication must be completed in the journal before graph commit.")

    proposals = body.get("proposed_provider_installations")
    edges = body.get("proposed_consumer_edges")
    resource_proposals = body.get("proposed_resources")
    if not isinstance(proposals, list) or not isinstance(edges, list) or not isinstance(resource_proposals, list):
        raise InstallationExecutionError("invalid_install_plan_graph", "Install plan graph proposals are malformed.")
    published_by_id = {item.provider_installation_id: item for item in published_providers}
    if len(published_by_id) != len(published_providers):
        raise InstallationExecutionError("duplicate_published_provider", "A provider publication was supplied more than once.")
    proposal_ids = {item.get("installation_id") for item in proposals if isinstance(item, dict)}
    if len(proposal_ids) != len(proposals) or set(published_by_id) != proposal_ids:
        raise InstallationExecutionError("provider_publication_set_mismatch", "Every proposed provider must have exactly one published provider handle.")

    now = datetime.now(timezone.utc).isoformat()
    provider_records: list[dict[str, Any]] = []
    provider_resource_ids: dict[str, str] = {}
    for proposal in proposals:
        if not isinstance(proposal, dict):
            raise InstallationExecutionError("invalid_provider_plan", "Provider proposal is malformed.")
        installation_id = proposal.get("installation_id")
        published = published_by_id[installation_id]
        provisioning = proposal.get("provisioning")
        if not isinstance(provisioning, dict):
            raise InstallationExecutionError("invalid_provider_plan", "Provider provisioning metadata is malformed.")

        if proposal.get("kind") == "python-runtime" and provisioning.get("strategy") == "python-wheel-set":
            if not isinstance(published, PublishedPythonProviderInstallation):
                raise InstallationExecutionError("provider_publication_mismatch", "Python runtime proposal requires a published Python provider environment.")
            if (
                proposal.get("provider_id") != published.provider_id
                or proposal.get("provider_version") != published.provider_version
                or proposal.get("location_id") != published.environment.location_id
            ):
                raise InstallationExecutionError("provider_publication_mismatch", "Published provider identity does not match its immutable plan proposal.")
            publication_step = steps.get(f"python_provider_{installation_id}_publish")
            try:
                info = published.environment.path.lstat()
                live_identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
            except OSError as exc:
                raise InstallationExecutionError("provider_publication_unavailable", "Published provider environment cannot be inspected.") from exc
            if (
                live_identity != published.directory_identity
                or stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode)
                or publication_step is None or publication_step["status"] != "completed"
                or publication_step["result"].get("provider_installation_id") != installation_id
                or publication_step["result"].get("directory_identity") != list(live_identity)
                or publication_step["result"].get("lock_digest") != published.environment.lock_digest
            ):
                raise InstallationExecutionError("provider_publication_identity_mismatch", "Published provider environment does not match its completed journal record.")
            matching_resources = [
                item for item in resource_proposals
                if isinstance(item, dict)
                and item.get("provider_installation_id") == installation_id
                and item.get("kind") == "python-environment"
            ]
            if len(matching_resources) != 1:
                raise InstallationExecutionError("provider_resource_mismatch", "Each Python runtime provider must have exactly one planned environment resource.")
            provider_resource_ids[installation_id] = matching_resources[0]["resource_id"]

        elif proposal.get("kind") == "service" and provisioning.get("strategy") == "managed-service-archive":
            if not isinstance(published, PublishedServiceArchive):
                raise InstallationExecutionError("provider_publication_mismatch", "Archive-backed Service proposal requires a published Service source archive.")
            if (
                proposal.get("provider_id") != published.provider_id
                or proposal.get("provider_version") != published.provider_version
                or proposal.get("location_id") != published.location_id
            ):
                raise InstallationExecutionError("provider_publication_mismatch", "Published Service archive identity does not match its immutable plan.")
            archive_declaration = provisioning.get("archive")
            if (
                not isinstance(archive_declaration, dict)
                or published.sha256 != archive_declaration.get("sha256")
                or published.revision != archive_declaration.get("revision")
            ):
                raise InstallationExecutionError("provider_publication_mismatch", "Published Service archive does not match its pinned source declaration.")
            publication_step = steps.get(f"service_provider_{installation_id}_publish")
            try:
                info = published.path.lstat()
                live_identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
            except OSError as exc:
                raise InstallationExecutionError("provider_publication_unavailable", "Published Service source cannot be inspected.") from exc
            if (
                live_identity != published.directory_identity
                or stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode)
                or publication_step is None or publication_step["status"] != "completed"
                or publication_step["result"].get("provider_installation_id") != installation_id
                or publication_step["result"].get("directory_identity") != list(live_identity)
                or publication_step["result"].get("sha256") != published.sha256
            ):
                raise InstallationExecutionError("provider_publication_identity_mismatch", "Published Service source does not match its completed journal record.")
            matching_resources = [
                item for item in resource_proposals
                if isinstance(item, dict) and item.get("provider_installation_id") == installation_id
                and item.get("kind") == "service-instance"
            ]
            if len(matching_resources) != 1:
                raise InstallationExecutionError("provider_resource_mismatch", "Archive-backed Service providers require exactly one Service instance resource.")
            provider_resource_ids[installation_id] = matching_resources[0]["resource_id"]

        elif (
            (proposal.get("kind") == "integration" and provisioning.get("strategy") == "package-payload")
            or (proposal.get("kind") == "service" and provisioning.get("strategy") == "managed-service")
        ):
            if not isinstance(published, PublishedPackagePayloadProviderInstallation):
                raise InstallationExecutionError("provider_publication_mismatch", "Package-owned Integration or managed Service proposal requires a verified package provider handle.")
            supplier = proposal.get("supplier")
            if (
                not isinstance(supplier, dict)
                or proposal.get("provider_id") != published.provider_id
                or proposal.get("provider_version") != published.provider_version
                or published.plugin_id != package["plugin_id"]
                or published.package is not published_package
                or published.component_id != supplier.get("component_id")
            ):
                raise InstallationExecutionError("provider_publication_mismatch", "Package-payload provider identity does not match its package and immutable plan.")
            verification_step = steps.get(f"package_payload_provider_{installation_id}_verification")
            try:
                info = published_package.result.install_dir.lstat()
                live_identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
            except OSError as exc:
                raise InstallationExecutionError("package_publication_unavailable", "Published package directory cannot be inspected for its provider.") from exc
            if (
                live_identity != published.package_directory_identity
                or stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode)
                or verification_step is None or verification_step["status"] != "completed"
                or verification_step["result"].get("provider_installation_id") != installation_id
                or verification_step["result"].get("package_directory_identity") != list(live_identity)
                or verification_step["result"].get("component_id") != published.component_id
            ):
                raise InstallationExecutionError("provider_publication_identity_mismatch", "Package-payload provider does not match its completed verification journal record.")
            matching_resources = [
                item for item in resource_proposals
                if isinstance(item, dict) and item.get("provider_installation_id") == installation_id
            ]
            if proposal.get("kind") == "integration":
                if matching_resources:
                    raise InstallationExecutionError("provider_resource_mismatch", "Package-payload Integration providers do not create a separate managed resource.")
            else:
                if len(matching_resources) != 1 or matching_resources[0].get("kind") != "service-instance":
                    raise InstallationExecutionError("provider_resource_mismatch", "Managed Service providers require exactly one planned Service instance resource.")
                provider_resource_ids[installation_id] = matching_resources[0]["resource_id"]

        else:
            raise InstallationExecutionError("unsupported_provider_strategy", "The package executor supports Python wheel-set, package-payload Integration, and managed Service providers.")

        provider_records.append({
            "installation_id": installation_id,
            "provider_id": proposal["provider_id"],
            "provider_version": proposal["provider_version"],
            "kind": proposal["kind"],
            "scope": proposal["scope"],
            "coexistence": proposal["coexistence"],
            "instances": proposal["instances"],
            "provisioning": proposal["provisioning"],
            "location_id": proposal["location_id"],
            "source": proposal["source"],
            "verification_status": "verified",
            "lifecycle_state": "installed",
            "created_at": now,
            "updated_at": now,
        })

    current_providers = {item["installation_id"]: item for item in state["providers"]}
    current_resources = {item["resource_id"] for item in state["resources"]}
    proposed_resource_ids = {item["resource_id"] for item in resource_proposals if isinstance(item, dict) and isinstance(item.get("resource_id"), str)}
    if len(proposed_resource_ids) != len(resource_proposals):
        raise InstallationExecutionError("invalid_install_plan_graph", "Managed resource proposals are malformed or duplicated.")
    for edge in edges:
        if not isinstance(edge, dict):
            raise InstallationExecutionError("invalid_install_plan_graph", "Consumer edge proposal is malformed.")
        installation_id = edge.get("provider_installation_id")
        proposed = next((item for item in provider_records if item["installation_id"] == installation_id), None)
        existing = current_providers.get(installation_id)
        provider_record = proposed or existing
        if provider_record is None or provider_record.get("provider_id") != edge.get("provider_id"):
            raise InstallationExecutionError("consumer_provider_unresolved", "A consumer edge does not resolve to a matching committed or newly published provider.")
        if edge.get("action") == "provision" and proposed is None:
            raise InstallationExecutionError("consumer_provider_unresolved", "A provision edge must resolve to a provider published by this operation.")
        resource_id = edge.get("resource_id")
        if resource_id is not None and resource_id not in proposed_resource_ids and resource_id not in current_resources:
            raise InstallationExecutionError("consumer_resource_unresolved", "A consumer edge references a resource absent from both the plan and committed graph.")
    consumer_records = []
    for edge in edges:
        consumer_records.append({
            "edge_id": edge["edge_id"],
            "consumer": edge["consumer"],
            "requirement_id": edge["requirement_id"],
            "provider_id": edge["provider_id"],
            "provider_installation_id": edge["provider_installation_id"],
            "resource_id": edge.get("resource_id"),
            "state": "committed",
        })

    resource_records = []
    for resource in resource_proposals:
        provider_id = resource.get("provider_installation_id")
        if provider_id not in published_by_id or provider_id not in provider_resource_ids:
            raise InstallationExecutionError("resource_provider_unresolved", "A proposed managed resource does not resolve to a newly published provider.")
        resource_records.append({
            "resource_id": resource["resource_id"],
            "kind": resource["kind"],
            "provider_installation_id": provider_id,
            "location_id": resource["location_id"],
            "data_location_id": resource.get("data_location_id"),
            "config_location_id": resource.get("config_location_id"),
            "retention_policy": resource.get("retention_policy", "remove_with_provider"),
            "cleanup_state": "none",
            "created_at": now,
            "updated_at": now,
        })

    existing_provider_ids = set(current_providers)
    existing_resource_ids = {item["resource_id"] for item in state["resources"]}
    existing_edge_ids = {item["edge_id"] for item in state["consumers"]}
    if (
        any(item["installation_id"] in existing_provider_ids for item in provider_records)
        or any(item["resource_id"] in existing_resource_ids for item in resource_records)
        or any(item["edge_id"] in existing_edge_ids for item in consumer_records)
    ):
        raise InstallationExecutionError("graph_identity_conflict", "Install plan graph identities already exist in manager state.")

    try:
        return store.commit_update_operation(
            operation_id,
            remove_consumer_edge_ids=body.get("remove_consumer_edge_ids", []),
            remove_provider_installation_ids=body.get("remove_provider_installation_ids", []),
            remove_resource_ids=body.get("remove_resource_ids", []),
            detach_resource_ids=body.get("detach_resource_ids", []),
            remove_user_intent_resource_ids=body.get("remove_user_intent_resource_ids", []),
            providers=provider_records,
            consumers=consumer_records,
            resources=resource_records,
            expected_graph_digest=expected_graph_digest,
            commit_step={
                "step_id": "manager_graph_commit",
                "action": "commit_updated_manager_dependency_graph",
                "resource_ids": [],
                "status": "completed",
                "result": {
                    "removed_consumer_edge_ids": body.get("remove_consumer_edge_ids", []),
                    "removed_provider_installation_ids": body.get("remove_provider_installation_ids", []),
                    "removed_resource_ids": body.get("remove_resource_ids", []),
                    "detached_resource_ids": body.get("detach_resource_ids", []),
                    "removed_provider_records": [
                        deepcopy(item) for item in state["providers"]
                        if item["installation_id"] in set(body.get("remove_provider_installation_ids", []))
                    ],
                    "removed_resource_records": [
                        deepcopy(item) for item in state["resources"]
                        if item["resource_id"] in set(body.get("remove_resource_ids", []))
                    ],
                    "removed_user_intents": [
                        deepcopy(item) for item in state["user_intents"]
                        if item["resource_id"] in set(body.get("remove_user_intent_resource_ids", []))
                    ],
                    "provider_installation_ids": sorted(item["installation_id"] for item in provider_records),
                    "resource_ids": sorted(item["resource_id"] for item in resource_records),
                    "consumer_edge_ids": sorted(item["edge_id"] for item in consumer_records),
                },
                "compensation": None,
            },
        )
    except InstallationManagerStateError as exc:
        raise InstallationExecutionError(exc.code, str(exc)) from exc



def execute_package_install_operation(
    store: InstallationManagerStateStore,
    plan: Mapping[str, Any],
    source_path: str | os.PathLike[str],
    registry: PluginRegistry,
    environment_manager: PythonProviderEnvironmentManager,
    *,
    managed_root: str | os.PathLike[str] | None = None,
    artifact_cache: Any = None,
    service_archive_manager: ServiceArchiveEnvironmentManager | None = None,
    progress_callback: Any = None,
) -> dict[str, Any]:
    """Execute a complete package install using journaled transaction steps.

    New provider provisioning supports Python runtime wheel sets plus
    package-owned Integration and managed Service components. Service instance
    resources are recorded with the provider graph; process activation remains
    a separate lifecycle operation. The graph commit is the irreversible
    transaction boundary; registry publication follows it.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(registry, PluginRegistry):
        raise InstallationExecutionError("invalid_registry", "A PluginRegistry is required.")
    if not isinstance(environment_manager, PythonProviderEnvironmentManager):
        raise InstallationExecutionError("invalid_environment_manager", "A PythonProviderEnvironmentManager is required.")

    body, _digest = _plan_body(plan)
    proposals = body.get("proposed_provider_installations")
    if not isinstance(proposals, list):
        raise InstallationExecutionError("invalid_provider_plan", "Install plan provider proposals are invalid.")
    for proposal in proposals:
        provisioning = proposal.get("provisioning") if isinstance(proposal, dict) else None
        supported_python = (
            isinstance(proposal, dict)
            and proposal.get("kind") == "python-runtime"
            and isinstance(provisioning, dict)
            and provisioning.get("strategy") == "python-wheel-set"
        )
        supported_package_payload = (
            isinstance(proposal, dict)
            and proposal.get("kind") == "integration"
            and isinstance(provisioning, dict)
            and provisioning.get("strategy") == "package-payload"
        )
        supported_managed_service = (
            isinstance(proposal, dict)
            and proposal.get("kind") == "service"
            and isinstance(provisioning, dict)
            and provisioning.get("strategy") == "managed-service"
        )
        supported_service_archive = (
            isinstance(proposal, dict)
            and proposal.get("kind") == "service"
            and isinstance(provisioning, dict)
            and provisioning.get("strategy") == "managed-service-archive"
        )
        if not (supported_python or supported_package_payload or supported_managed_service or supported_service_archive):
            raise InstallationExecutionError(
                "unsupported_provider_strategy",
                "The package executor supports Python wheel-set, package-payload Integration, and managed Service providers.",
            )

    staged_package: StagedPackageInstallation | None = None
    staged_providers: list[StagedPythonProviderInstallation] = []
    staged_service_archives: list[StagedServiceArchive] = []
    archive_manager = service_archive_manager or ServiceArchiveEnvironmentManager()
    try:
        if callable(progress_callback):
            progress_callback("Staging the plugin package…")
        staged_package = stage_package_install_operation(
            store, plan, source_path, managed_root=managed_root
        )
        for proposal in proposals:
            if callable(progress_callback):
                label = proposal.get("provider_id") or proposal.get("kind", "provider")
                progress_callback(f"Provisioning required provider: {label}…")
            if proposal["kind"] == "python-runtime":
                staged_providers.append(
                    stage_python_provider_installation_operation(
                        store,
                        plan,
                        staged_package,
                        proposal["installation_id"],
                        environment_manager,
                        artifact_cache=artifact_cache,
                        **({"progress_callback": progress_callback} if callable(progress_callback) else {}),
                    )
                )
            elif proposal["kind"] == "service" and proposal.get("provisioning", {}).get("strategy") == "managed-service-archive":
                staged_service_archives.append(
                    stage_service_archive_provider_installation_operation(
                        store, plan, proposal["installation_id"], archive_manager
                    )
                )

        if callable(progress_callback):
            progress_callback("Publishing the staged package…")
        published_package = publish_package_install_operation(
            store, plan, staged_package
        )
        published_providers: list[Any] = [
            publish_python_provider_installation_operation(
                store, plan, staged_provider, environment_manager
            )
            for staged_provider in staged_providers
        ]
        published_providers.extend(
            publish_service_archive_provider_installation_operation(
                store, plan, staged_provider, archive_manager
            )
            for staged_provider in staged_service_archives
        )
        for proposal in proposals:
            if proposal["kind"] == "integration" or (proposal["kind"] == "service" and proposal.get("provisioning", {}).get("strategy") == "managed-service"):
                published_providers.append(
                    verify_package_payload_provider_installation_operation(
                        store, plan, published_package, proposal["installation_id"]
                    )
                )
        if callable(progress_callback):
            progress_callback("Committing installed providers and package state…")
        graph_commit = commit_package_install_graph_operation(
            store, plan, published_package, published_providers
        )
        if callable(progress_callback):
            progress_callback("Registering the installed plugin…")
        registry_entry = publish_package_install_registry_operation(
            store, plan, published_package, registry
        )
        return {
            "operation_id": operation_id_for_plan(plan),
            "graph_commit": graph_commit,
            "registry_entry": registry_entry,
        }
    except Exception:
        latest = store.read_state()
        operation_id = operation_id_for_plan(plan)
        operation = next(
            (item for item in latest["operations"] if item["operation_id"] == operation_id),
            None,
        )
        if (
            operation is not None
            and operation["phase"] in {"applying", "compensating"}
            and operation["commit_marker"] is False
        ):
            recover_precommit_package_install_operation(
                store,
                operation_id,
                environment_manager,
                managed_root=managed_root,
                service_archive_manager=archive_manager,
            )
        raise
    finally:
        if staged_package is not None:
            staged_package.close()

def execute_package_update_operation(
    store: InstallationManagerStateStore,
    plan: Mapping[str, Any],
    source_path: str | os.PathLike[str],
    registry: PluginRegistry,
    environment_manager: PythonProviderEnvironmentManager,
    *,
    managed_root: str | os.PathLike[str] | None = None,
    artifact_cache: Any = None,
    service_archive_manager: ServiceArchiveEnvironmentManager | None = None,
    progress_callback: Any = None,
) -> dict[str, Any]:
    """Execute a complete package update through its journaled transaction.

    The manager graph commit is the irreversible boundary. Before it, failures
    compensate operation-owned generated files, replacement package content,
    and newly published providers. After it, registry publication and cleanup
    are recoverable post-commit work.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(registry, PluginRegistry):
        raise InstallationExecutionError("invalid_registry", "A PluginRegistry is required.")
    if not isinstance(environment_manager, PythonProviderEnvironmentManager):
        raise InstallationExecutionError("invalid_environment_manager", "A PythonProviderEnvironmentManager is required.")

    body, _digest = _plan_body(plan)
    if body.get("operation_type") != "update" or body.get("executable") is not True:
        raise InstallationExecutionError("unsupported_operation", "Only executable package update plans can be executed.")
    proposals = body.get("proposed_provider_installations")
    if not isinstance(proposals, list):
        raise InstallationExecutionError("invalid_provider_plan", "Update plan provider proposals are invalid.")
    for proposal in proposals:
        provisioning = proposal.get("provisioning") if isinstance(proposal, dict) else None
        supported = (
            isinstance(proposal, dict)
            and (
                (proposal.get("kind") == "python-runtime" and isinstance(provisioning, dict) and provisioning.get("strategy") == "python-wheel-set")
                or (proposal.get("kind") == "integration" and isinstance(provisioning, dict) and provisioning.get("strategy") == "package-payload")
                or (proposal.get("kind") == "service" and isinstance(provisioning, dict) and provisioning.get("strategy") in {"managed-service", "managed-service-archive"})
            )
        )
        if not supported:
            raise InstallationExecutionError("unsupported_provider_strategy", "The package update executor encountered an unsupported provider strategy.")

    archive_manager = service_archive_manager or ServiceArchiveEnvironmentManager()
    staged_package: StagedPackageReplacement | None = None
    staged_python: list[StagedPythonProviderInstallation] = []
    staged_archives: list[StagedServiceArchive] = []
    try:
        if callable(progress_callback):
            progress_callback("Staging the replacement plugin package…")
        staged_package = stage_package_replacement_operation(
            store, plan, source_path, managed_root=managed_root,
        )
        for proposal in proposals:
            if callable(progress_callback):
                label = proposal.get("provider_id") or proposal.get("kind", "provider")
                progress_callback(f"Provisioning replacement provider: {label}…")
            if proposal["kind"] == "python-runtime":
                staged_python.append(stage_python_provider_installation_operation(
                    store, plan, staged_package, proposal["installation_id"],
                    environment_manager, artifact_cache=artifact_cache,
                    **({"progress_callback": progress_callback} if callable(progress_callback) else {}),
                ))
            elif proposal["kind"] == "service" and proposal.get("provisioning", {}).get("strategy") == "managed-service-archive":
                staged_archives.append(stage_service_archive_provider_installation_operation(
                    store, plan, proposal["installation_id"], archive_manager,
                ))

        if callable(progress_callback):
            progress_callback("Reconciling retained Service files…")
        reconcile_update_generated_service_files_operation(store, operation_id_for_plan(plan), archive_manager)

        if callable(progress_callback):
            progress_callback("Publishing the replacement plugin package…")
        publish_package_replacement_operation(store, plan, staged_package)
        published_package = published_package_replacement_handle(staged_package)

        published_providers: list[Any] = []
        for staged in staged_python:
            published_providers.append(publish_python_provider_installation_operation(
                store, plan, staged, environment_manager,
            ))
        for staged in staged_archives:
            published_providers.append(publish_service_archive_provider_installation_operation(
                store, plan, staged, archive_manager,
            ))
        for proposal in proposals:
            if proposal["kind"] == "integration" or (
                proposal["kind"] == "service"
                and proposal.get("provisioning", {}).get("strategy") == "managed-service"
            ):
                published_providers.append(verify_package_payload_provider_installation_operation(
                    store, plan, published_package, proposal["installation_id"],
                ))

        if callable(progress_callback):
            progress_callback("Committing the updated provider graph…")
        graph_commit = commit_package_update_graph_operation(
            store, plan, published_package, published_providers,
        )
        if callable(progress_callback):
            progress_callback("Publishing the updated plugin registry entry…")
        registry_entry = recover_package_update_postcommit_operation(
            store, operation_id_for_plan(plan), registry,
            managed_root=managed_root,
            environment_manager=environment_manager,
            service_archive_manager=archive_manager,
        )
        return {
            "operation_id": operation_id_for_plan(plan),
            "graph_commit": graph_commit,
            "registry_entry": registry_entry,
        }
    except Exception:
        operation_id = operation_id_for_plan(plan)
        latest = store.read_state()
        operation = next(
            (item for item in latest["operations"] if item["operation_id"] == operation_id),
            None,
        )
        if (
            operation is not None
            and operation["phase"] in {"applying", "compensating"}
            and operation["commit_marker"] is False
        ):
            recover_precommit_package_install_operation(
                store, operation_id, environment_manager,
                managed_root=managed_root,
                service_archive_manager=archive_manager,
            )
        raise
    finally:
        if staged_package is not None:
            staged_package.close()


def publish_package_install_registry_operation(
    store: InstallationManagerStateStore,
    plan: Mapping[str, Any],
    published_package: PublishedPackageInstallation,
    registry: PluginRegistry,
) -> PluginRegistryEntry:
    """Publish the PluginRegistry entry after the manager graph is committed.

    Registry publication is a post-commit follow-up. A failure records
    activation-pending work and never compensates the committed package/provider
    graph. Repeated calls reconcile an already-written registry entry.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(published_package, PublishedPackageInstallation):
        raise InstallationExecutionError("invalid_published_package", "A published package handle is required.")
    if not isinstance(registry, PluginRegistry):
        raise InstallationExecutionError("invalid_registry", "A PluginRegistry is required.")

    body, digest = _plan_body(plan)
    if body.get("operation_type") != "install" or body.get("executable") is not True:
        raise InstallationExecutionError("unsupported_operation", "Only executable package install plans can publish registry entries.")
    operation_id = operation_id_for_plan(plan)
    package = body.get("package")
    if (
        not isinstance(package, dict)
        or published_package.plugin_id != package.get("plugin_id")
        or published_package.plugin_version != package.get("version")
    ):
        raise InstallationExecutionError("package_plan_mismatch", "The published package does not match the immutable install plan.")

    state = store.read_state()
    operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
    if (
        operation is None
        or operation["phase"] not in {"committed", "activation_pending", "cleanup_pending"}
        or not operation["commit_marker"]
        or operation["plan_digest"] != digest
        or operation["plan_snapshot"] != body
    ):
        raise InstallationExecutionError("operation_not_committed", "The exact install operation must have its durable graph commit marker before registry publication.")

    steps = {item["step_id"]: item for item in operation["steps"]}
    package_step = steps.get("package_directory_publication")
    graph_step = steps.get("manager_graph_commit")
    if (
        package_step is None or package_step["status"] != "completed"
        or graph_step is None or graph_step["status"] != "completed"
    ):
        raise InstallationExecutionError("commit_not_journaled", "Package publication and manager graph commit must both be journaled before registry publication.")

    target = published_package.result.install_dir
    try:
        info = target.lstat()
    except OSError as exc:
        raise InstallationExecutionError("published_package_unavailable", "The published package directory is unavailable.") from exc
    identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
    if (
        stat.S_ISLNK(info.st_mode)
        or not stat.S_ISDIR(info.st_mode)
        or identity != published_package.directory_identity
        or package_step["result"].get("directory_identity") != list(identity)
        or package_step["result"].get("plugin_id") != published_package.plugin_id
        or package_step["result"].get("plugin_version") != published_package.plugin_version
        or package_step["result"].get("location") != target.name
    ):
        raise InstallationExecutionError("published_package_identity_mismatch", "The package directory does not match its journaled publication identity.")

    step_id = "plugin_registry_publication"
    existing_step = steps.get(step_id)
    try:
        current_entry = registry.get_entry(published_package.plugin_id)
    except PluginRegistryError as exc:
        raise InstallationExecutionError("registry_unavailable", "The PluginRegistry could not be read.") from exc

    if current_entry is not None and (
        current_entry.plugin_version != published_package.plugin_version
        or current_entry.install_dir != published_package.plugin_id
    ):
        raise InstallationExecutionError("registry_conflict", "A different installation is already registered for this package id.")

    if existing_step is not None and existing_step["status"] == "completed":
        if current_entry is None:
            raise InstallationExecutionError("registry_journal_mismatch", "The journal records registry publication but the registry entry is missing.")
        return current_entry
    if existing_step is None:
        try:
            store.record_operation_step_intent(
                operation_id,
                step_id=step_id,
                action="register_installed_package",
                compensation=None,
            )
        except InstallationManagerStateError as exc:
            raise InstallationExecutionError(exc.code, str(exc)) from exc

    try:
        if current_entry is None:
            current_entry = registry.register_installation(
                published_package.plugin_id,
                published_package.plugin_version,
            )
        store.record_operation_step_result(
            operation_id,
            step_id,
            result={
                "plugin_id": current_entry.plugin_id,
                "plugin_version": current_entry.plugin_version,
                "install_dir": current_entry.install_dir,
                "installed_at": current_entry.installed_at,
            },
        )
    except Exception as exc:
        try:
            latest = store.read_state()
            latest_operation = next(item for item in latest["operations"] if item["operation_id"] == operation_id)
            if latest_operation["phase"] == "committed":
                store.transition_operation(
                    operation_id,
                    "activation_pending",
                    pending_work=[{
                        "kind": "activation",
                        "resource_id": operation_id,
                        "step_id": step_id,
                    }],
                    outcome="plugin_registry_publication_pending",
                )
            elif latest_operation["phase"] == "activation_pending":
                store.transition_operation(
                    operation_id,
                    "activation_pending",
                    pending_work=[{
                        "kind": "activation",
                        "resource_id": operation_id,
                        "step_id": step_id,
                    }],
                    outcome="plugin_registry_publication_pending",
                )
        except Exception:
            pass
        if isinstance(exc, InstallationExecutionError):            raise
        raise InstallationExecutionError("registry_publication_pending", "The package graph is committed, but PluginRegistry publication needs recovery.") from exc

    latest = store.read_state()
    latest_operation = next(item for item in latest["operations"] if item["operation_id"] == operation_id)
    if latest_operation["phase"] == "activation_pending":
        store.transition_operation(
            operation_id,
            "activation_pending",
            pending_work=[],
            outcome="plugin_registry_published",
        )
    return current_entry


def compensate_package_install_publication_operation(
    store: InstallationManagerStateStore,
    operation_id: str,
    *,
    managed_root: str | os.PathLike[str] | None = None,
) -> bool:
    """Remove only the exact package directory published by an uncommitted operation.

    The journal remains authoritative after restart. A missing target is an
    idempotent success; a replacement, linked, or otherwise unverifiable target
    is never removed. This compensates package publication only, not package
    staging locks or provider environments.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(operation_id, str) or not operation_id:
        raise InstallationExecutionError("invalid_operation_id", "A non-empty operation id is required.")

    state = store.read_state()
    operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
    if (
        operation is None
        or operation["operation_type"] not in {"install", "update"}
        or operation["phase"] not in {"applying", "compensating"}
        or operation["commit_marker"] is not False
    ):
        raise InstallationExecutionError("operation_not_compensatable", "Package compensation requires an applying or compensating uncommitted install.")
    steps = {item["step_id"]: item for item in operation["steps"]}
    publication = steps.get("package_directory_publication")
    if publication is None or publication["status"] not in {"intent", "completed"}:
        raise InstallationExecutionError("package_publication_not_pending", "The operation has no unresolved or completed package publication to compensate.")
    staging = steps.get("package_staging_directory")
    if staging is None or staging["status"] != "completed":
        raise InstallationExecutionError("package_staging_not_journaled", "The package staging identity is required for safe compensation.")

    result = publication["result"] if publication["status"] == "completed" else staging["result"]
    identity_value = result.get("directory_identity")
    if (
        not isinstance(identity_value, list)
        or len(identity_value) != 3
        or any(type(value) is not int for value in identity_value)
    ):
        raise InstallationExecutionError("package_identity_not_journaled", "The package directory identity is missing or invalid.")
    recorded_root = (
        publication["result"].get("managed_root")
        if publication["status"] == "completed"
        else staging["result"].get("managed_root")
    )
    if recorded_root is not None and (
        not isinstance(recorded_root, str) or not recorded_root or not Path(recorded_root).is_absolute()
    ):
        raise InstallationExecutionError("invalid_managed_root", "The journaled package root must be an absolute path.")
    if managed_root is not None:
        root = Path(managed_root).expanduser().absolute()
        if recorded_root is not None and root != Path(recorded_root):
            raise InstallationExecutionError("managed_root_mismatch", "The supplied managed root differs from the journaled package root.")
    elif recorded_root is not None:
        root = Path(recorded_root)
    else:
        raise InstallationExecutionError("managed_root_not_journaled", "The package root is unavailable for safe restart compensation.")

    package = operation["plan_snapshot"].get("package")
    if not isinstance(package, dict) or not isinstance(package.get("plugin_id"), str):
        raise InstallationExecutionError("invalid_package_target", "The operation package identity is invalid.")
    target = root / package["plugin_id"]
    try:
        root_info = root.lstat()
    except OSError as exc:
        raise InstallationExecutionError("package_root_unavailable", "The package managed root is unavailable.") from exc
    if stat.S_ISLNK(root_info.st_mode) or not stat.S_ISDIR(root_info.st_mode):
        raise InstallationExecutionError("unsafe_package_root", "The package managed root must be a real directory.")

    compensation_id = "package_directory_compensation"
    current_step = steps.get(compensation_id)
    if current_step is not None and current_step["status"] == "compensated":
        return True
    if current_step is None:
        if operation["phase"] == "applying":
            store.transition_operation(operation_id, "compensating", outcome="package_publication_compensation")
        store.record_operation_step_intent(
            operation_id,
            step_id=compensation_id,
            action="remove_operation_owned_published_package_directory",
            compensation=None,
        )

    try:
        info = target.lstat()
    except FileNotFoundError:
        info = None
    except OSError as exc:
        raise InstallationExecutionError("published_package_unavailable", "The published package target could not be inspected.") from exc

    if info is not None:
        identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
        if (
            stat.S_ISLNK(info.st_mode)
            or not stat.S_ISDIR(info.st_mode)
            or identity != tuple(identity_value)
        ):
            raise InstallationExecutionError("published_package_identity_mismatch", "The package target is not the exact directory owned by this operation.")
        try:
            shutil.rmtree(target)
        except OSError as exc:
            raise InstallationExecutionError("package_compensation_failed", "The operation-owned package directory could not be removed.") from exc

    store.record_operation_step_result(
        operation_id,
        compensation_id,
        result={"location": package["plugin_id"], "directory_removed": info is not None},
        status="compensated",
    )
    return True


def compensate_package_install_staging_operation(
    store: InstallationManagerStateStore,
    operation_id: str,
    *,
    managed_root: str | os.PathLike[str] | None = None,
) -> bool:
    """Remove only the exact package staging directory owned by an operation."""
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(operation_id, str) or not operation_id:
        raise InstallationExecutionError("invalid_operation_id", "A non-empty operation id is required.")

    state = store.read_state()
    operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
    if (
        operation is None
        or operation["operation_type"] not in {"install", "update"}
        or operation["phase"] not in {"applying", "compensating"}
        or operation["commit_marker"] is not False
    ):
        raise InstallationExecutionError("operation_not_compensatable", "Package staging compensation requires an applying or compensating uncommitted install.")

    steps = {item["step_id"]: item for item in operation["steps"]}
    staging = steps.get("package_staging_directory")
    if staging is None or staging["status"] != "completed":
        raise InstallationExecutionError("package_staging_identity_not_journaled", "A completed staging identity is required; an unverified staging directory will not be removed.")
    result = staging["result"]
    location = result.get("location")
    identity_value = result.get("directory_identity")
    recorded_root = result.get("managed_root")
    if (
        not isinstance(location, str)
        or not location
        or Path(location).is_absolute()
        or Path(location).name != location
        or location in {".", ".."}
    ):
        raise InstallationExecutionError("invalid_package_staging_location", "The journaled staging location must be a single relative path component.")
    if (
        not isinstance(identity_value, list)
        or len(identity_value) != 3
        or any(type(value) is not int for value in identity_value)
    ):
        raise InstallationExecutionError("package_identity_not_journaled", "The package staging directory identity is missing or invalid.")
    if not isinstance(recorded_root, str) or not recorded_root or not Path(recorded_root).is_absolute():
        raise InstallationExecutionError("managed_root_not_journaled", "The package staging root is unavailable for safe restart compensation.")
    root = Path(managed_root).expanduser().absolute() if managed_root is not None else Path(recorded_root)
    if root != Path(recorded_root):
        raise InstallationExecutionError("managed_root_mismatch", "The supplied managed root differs from the journaled package root.")

    compensation_id = "package_staging_compensation"
    current_step = steps.get(compensation_id)
    if current_step is not None and current_step["status"] == "compensated":
        return True
    if current_step is None:
        if operation["phase"] == "applying":
            store.transition_operation(operation_id, "compensating", outcome="package_staging_compensation")
        store.record_operation_step_intent(
            operation_id,
            step_id=compensation_id,
            action="remove_operation_owned_package_staging_directory",
        )

    try:
        root_info = root.lstat()
    except OSError as exc:
        raise InstallationExecutionError("package_root_unavailable", "The package managed root is unavailable.") from exc
    if stat.S_ISLNK(root_info.st_mode) or not stat.S_ISDIR(root_info.st_mode):
        raise InstallationExecutionError("unsafe_package_root", "The package managed root must be a real directory.")

    target = root / location
    try:
        info = target.lstat()
    except FileNotFoundError:
        info = None
    except OSError as exc:
        raise InstallationExecutionError("package_staging_unavailable", "The package staging target could not be inspected.") from exc

    if info is not None:
        identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
        if (
            stat.S_ISLNK(info.st_mode)
            or not stat.S_ISDIR(info.st_mode)
            or identity != tuple(identity_value)
        ):
            raise InstallationExecutionError("package_staging_identity_mismatch", "The staging target is not the exact directory owned by this operation.")
        try:
            shutil.rmtree(target)
        except OSError as exc:
            raise InstallationExecutionError("package_staging_compensation_failed", "The operation-owned package staging directory could not be removed.") from exc

    store.record_operation_step_result(
        operation_id,
        compensation_id,
        result={"location": location, "directory_removed": info is not None},
        status="compensated",
    )
    return True


def recover_package_install_registry_operation(
    store: InstallationManagerStateStore,
    operation_id: str,
    registry: PluginRegistry,
    *,
    managed_root: str | os.PathLike[str] | None = None,
) -> PluginRegistryEntry:
    """Resume post-commit registry publication using only durable journal data.

    The published package handle is intentionally not required. Recovery
    reconstructs the package location from the journaled managed root (or the
    configured default for older journal entries), then verifies the recorded
    directory identity before delegating to the idempotent registry publisher.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(operation_id, str) or not operation_id:
        raise InstallationExecutionError("invalid_operation_id", "A non-empty operation id is required.")
    if not isinstance(registry, PluginRegistry):
        raise InstallationExecutionError("invalid_registry", "A PluginRegistry is required.")

    state = store.read_state()
    operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
    if (
        operation is None
        or operation["phase"] not in {"committed", "activation_pending", "cleanup_pending"}
        or operation["commit_marker"] is not True
    ):
        raise InstallationExecutionError("operation_not_committed", "Recovery requires a committed install operation.")
    body = operation["plan_snapshot"]
    digest = operation["plan_digest"]
    if (
        not isinstance(body, dict)
        or body.get("operation_type") != "install"
        or body.get("executable") is not True
        or canonical_plan_digest(body) != digest
    ):
        raise InstallationExecutionError("invalid_plan_snapshot", "The committed operation plan snapshot is invalid.")
    package = body.get("package")
    if not isinstance(package, dict) or set(package) != {"plugin_id", "version"}:
        raise InstallationExecutionError("invalid_package_target", "The committed operation package identity is invalid.")
    plugin_id, plugin_version = package["plugin_id"], package["version"]

    steps = {item["step_id"]: item for item in operation["steps"]}
    package_step = steps.get("package_directory_publication")
    graph_step = steps.get("manager_graph_commit")
    if (
        package_step is None or package_step["status"] != "completed"
        or graph_step is None or graph_step["status"] != "completed"
    ):
        raise InstallationExecutionError("commit_not_journaled", "Package publication and graph commit must be completed before recovery.")
    result = package_step["result"]
    identity_value = result.get("directory_identity")
    if (
        result.get("plugin_id") != plugin_id
        or result.get("plugin_version") != plugin_version
        or result.get("location") != plugin_id
        or not isinstance(identity_value, list)
        or len(identity_value) != 3
        or any(type(value) is not int for value in identity_value)
    ):
        raise InstallationExecutionError("package_publication_not_journaled", "The package publication journal identity is invalid.")

    recorded_root = result.get("managed_root")
    if recorded_root is not None and (
        not isinstance(recorded_root, str)
        or not recorded_root
        or not Path(recorded_root).is_absolute()
    ):
        raise InstallationExecutionError("invalid_managed_root", "The journaled package root must be an absolute path.")
    if managed_root is not None:
        root = Path(managed_root).expanduser().absolute()
        if recorded_root is not None and root != Path(recorded_root):
            raise InstallationExecutionError("managed_root_mismatch", "The supplied managed root differs from the journaled package root.")
    elif recorded_root is not None:
        root = Path(recorded_root)
    else:
        root = default_plugin_root()
    target = root / plugin_id
    try:
        root_info = root.lstat()
        target_info = target.lstat()
    except OSError as exc:
        raise InstallationExecutionError("published_package_unavailable", "The committed package directory or its managed root is unavailable.") from exc
    identity = (target_info.st_dev, target_info.st_ino, stat.S_IFMT(target_info.st_mode))
    if (
        stat.S_ISLNK(root_info.st_mode)
        or not stat.S_ISDIR(root_info.st_mode)
        or stat.S_ISLNK(target_info.st_mode)
        or not stat.S_ISDIR(target_info.st_mode)
        or identity != tuple(identity_value)
    ):
        raise InstallationExecutionError("published_package_identity_mismatch", "The package directory does not match the committed journal identity.")

    plan = dict(body)
    plan["plan_digest"] = digest
    reconstructed = PublishedPackageInstallation(
        plugin_id=plugin_id,
        plugin_version=plugin_version,
        directory_identity=identity,
        result=PackageInstallationResult(plugin_id, plugin_version, target, ()),
        handle=None,  # The registry follow-up uses only durable package facts.
    )
    return publish_package_install_registry_operation(store, plan, reconstructed, registry)



def cleanup_removed_package_update_providers(
    store: InstallationManagerStateStore,
    operation_id: str,
    *,
    environment_manager: PythonProviderEnvironmentManager | None = None,
    service_archive_manager: ServiceArchiveEnvironmentManager | None = None,
) -> list[str]:
    """Finalize only provider installations explicitly removed by a committed update."""
    operation = next(
        (item for item in store.read_state()["operations"] if item["operation_id"] == operation_id),
        None,
    )
    if operation is None or operation["operation_type"] != "update" or operation["commit_marker"] is not True:
        raise InstallationExecutionError("operation_not_committed", "Provider cleanup requires a committed package update.")
    plan = operation["plan_snapshot"]
    graph_step = next((item for item in operation["steps"] if item["step_id"] == "manager_graph_commit"), None)
    if graph_step is None or graph_step["status"] != "completed":
        raise InstallationExecutionError("update_graph_commit_missing", "Removed provider records are not journaled by the graph commit.")
    graph_result = graph_step["result"]
    records = graph_result.get("removed_provider_records")
    planned_ids = plan.get("remove_provider_installation_ids")
    if not isinstance(records, list) or not isinstance(planned_ids, list):
        raise InstallationExecutionError("removed_provider_records_missing", "The update commit does not contain its removed provider records.")
    record_ids = [item.get("installation_id") for item in records if isinstance(item, dict)]
    if len(record_ids) != len(records) or sorted(record_ids) != sorted(planned_ids) or len(record_ids) != len(set(record_ids)):
        raise InstallationExecutionError("removed_provider_records_mismatch", "Removed provider records do not match the immutable update plan.")

    completed: list[str] = []
    for provider in sorted(records, key=lambda item: item["installation_id"]):
        installation_id = provider["installation_id"]
        step_id = f"removed_provider_cleanup_{installation_id}"
        latest = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation_id)
        step = next((item for item in latest["steps"] if item["step_id"] == step_id), None)
        if step is not None and step["status"] == "completed":
            completed.append(installation_id)
            continue
        if step is None:
            store.record_operation_step_intent(
                operation_id,
                step_id=step_id,
                action="remove_obsolete_package_provider_installation",
                resource_ids=[installation_id],
                compensation=None,
            )
        provisioning = provider.get("provisioning")
        strategy = provisioning.get("strategy") if isinstance(provisioning, dict) else None
        try:
            if provider.get("kind") == "python-runtime" and strategy == "python-wheel-set":
                if environment_manager is None:
                    raise InstallationExecutionError("python_provider_manager_unavailable", "Python provider cleanup requires its environment manager.")
                resolved = environment_manager.resolve_published(provider)
                target = resolved.path
                info = target.lstat()
                identity = [info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)]
                published = PublishedPythonEnvironment(
                    provider_installation_id=resolved.provider_installation_id,
                    operation_id=resolved.operation_id,
                    location_id=resolved.location_id,
                    provider_version=resolved.provider_version,
                    path=resolved.path,
                    lock_digest=resolved.lock_digest,
                )
                removed = environment_manager.rollback_published(published)
                result = {"provider_installation_id": installation_id, "location": provider["location_id"], "directory_identity": identity, "directory_removed": removed}
            elif provider.get("kind") == "service" and strategy == "managed-service-archive":
                manager = service_archive_manager or ServiceArchiveEnvironmentManager()
                removed = manager.remove_published_provider_record(provider)
                result = {"provider_installation_id": installation_id, "location": provider["location_id"], "directory_removed": removed}
            elif strategy in {"package-payload", "managed-service"}:
                # These provider payloads live inside the predecessor package directory.
                # Its identity-checked quarantine finalization performs their cleanup.
                result = {"provider_installation_id": installation_id, "cleanup": "package_predecessor_finalization"}
            else:
                raise InstallationExecutionError("unsupported_provider_cleanup", "Removed provider uses an unsupported managed-resource cleanup strategy.")
            store.record_operation_step_result(operation_id, step_id, result=result)
            completed.append(installation_id)
        except (InstallationExecutionError, PythonProviderEnvironmentError, ServiceArchiveEnvironmentError):
            raise
        except Exception as exc:
            raise InstallationExecutionError("provider_cleanup_pending", "An obsolete provider installation could not be finalized.") from exc
    return completed


def _generated_service_step_prefix(provider_installation_id: str) -> str:
    token = hashlib.sha256(provider_installation_id.encode("utf-8")).hexdigest()[:20]
    return f"generated_service_{token}"


def reconcile_update_generated_service_files_operation(
    store: InstallationManagerStateStore,
    operation_id: str,
    service_archive_manager: ServiceArchiveEnvironmentManager,
) -> list[dict[str, Any]]:
    """Journal and apply additive generated files for retained Service providers."""
    operation = next((item for item in store.read_state()["operations"] if item["operation_id"] == operation_id), None)
    if operation is None or operation["operation_type"] != "update" or operation["phase"] != "applying" or operation["commit_marker"]:
        raise InstallationExecutionError("operation_not_applying", "Generated Service files require an applying, uncommitted update.")
    plan = operation["plan_snapshot"]
    if canonical_plan_digest(plan) != operation["plan_digest"]:
        raise InstallationExecutionError("invalid_plan_snapshot", "Generated Service reconciliation plan digest is invalid.")
    declarations = plan.get("generated_service_file_reconciliations", [])
    if not isinstance(declarations, list):
        raise InstallationExecutionError("generated_service_plan_invalid", "Generated Service reconciliation plan is invalid.")
    state = store.read_state()
    provider_records = {item["installation_id"]: item for item in state["providers"]}
    results = []
    for reconciliation in declarations:
        if not isinstance(reconciliation, dict):
            raise InstallationExecutionError("generated_service_plan_invalid", "Generated Service reconciliation entry is invalid.")
        installation_id = reconciliation.get("provider_installation_id")
        provider = provider_records.get(installation_id)
        files = reconciliation.get("generated_files")
        if (
            provider is None or canonical_plan_digest(provider) != reconciliation.get("provider_record_digest")
            or not isinstance(files, list) or len(files) > 32
        ):
            raise InstallationExecutionError("generated_service_provider_changed", "Retained Service provider no longer matches the immutable update plan.")
        for index, declaration in enumerate(files):
            stage_id = f"{_generated_service_step_prefix(installation_id)}_{index}_stage"
            publish_id = f"{_generated_service_step_prefix(installation_id)}_{index}_publish"
            latest = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation_id)
            steps = {item["step_id"]: item for item in latest["steps"]}
            stage_step = steps.get(stage_id)
            if stage_step is None:
                store.record_operation_step_intent(
                    operation_id, step_id=stage_id, action="stage_generated_service_file",
                    resource_ids=[installation_id], compensation={"action": "remove_operation_owned_generated_file"},
                )
                staged = service_archive_manager.stage_generated_file(
                    provider, operation_id=operation_id, index=index, declaration=declaration,
                )
                store.record_operation_step_result(operation_id, stage_id, result=staged)
            elif stage_step["status"] == "completed":
                staged = stage_step["result"]
            else:
                raise InstallationExecutionError("generated_service_stage_unresolved", "Generated Service staging has an unresolved journal intent.")
            latest = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation_id)
            publish_step = next((item for item in latest["steps"] if item["step_id"] == publish_id), None)
            if publish_step is None:
                store.record_operation_step_intent(
                    operation_id, step_id=publish_id, action="publish_generated_service_file",
                    resource_ids=[installation_id], compensation={"action": "remove_operation_owned_generated_file"},
                )
                published = service_archive_manager.publish_staged_generated_file(provider, staged)
                store.record_operation_step_result(operation_id, publish_id, result=published)
            elif publish_step["status"] != "completed":
                raise InstallationExecutionError("generated_service_publish_unresolved", "Generated Service publication has an unresolved journal intent.")
            else:
                published = publish_step["result"]
            results.append({
                "provider_installation_id": installation_id,
                "relative_path": declaration.get("path"),
                "created": published.get("created") is True,
            })
    return results


def compensate_update_generated_service_files_operation(
    store: InstallationManagerStateStore,
    operation_id: str,
    service_archive_manager: ServiceArchiveEnvironmentManager,
) -> list[str]:
    """Undo only generated files still linked to their operation-owned staging inode."""
    operation = next((item for item in store.read_state()["operations"] if item["operation_id"] == operation_id), None)
    if operation is None or operation["operation_type"] != "update" or operation["commit_marker"] or operation["phase"] not in {"applying", "compensating"}:
        raise InstallationExecutionError("operation_not_compensatable", "Generated Service compensation requires an uncommitted update.")
    plan = operation["plan_snapshot"]
    records = {item["installation_id"]: item for item in store.read_state()["providers"]}
    compensated = []
    for reconciliation in reversed(plan.get("generated_service_file_reconciliations", [])):
        installation_id = reconciliation["provider_installation_id"]
        provider = records.get(installation_id)
        if provider is None or canonical_plan_digest(provider) != reconciliation["provider_record_digest"]:
            raise InstallationExecutionError("generated_service_provider_changed", "Cannot safely compensate a changed retained Service provider.")
        for index, declaration in reversed(list(enumerate(reconciliation["generated_files"]))):
            stage_id = f"{_generated_service_step_prefix(installation_id)}_{index}_stage"
            publish_id = f"{_generated_service_step_prefix(installation_id)}_{index}_publish"
            latest = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation_id)
            steps = {item["step_id"]: item for item in latest["steps"]}
            stage_step = steps.get(stage_id)
            if stage_step is None:
                continue
            staged = stage_step["result"] if stage_step["status"] == "completed" else None
            if staged is None:
                staged = {"relative_path": declaration["path"], "sha256": declaration["sha256"]}
            compensation_id = f"{_generated_service_step_prefix(installation_id)}_{index}_compensation"
            if compensation_id not in steps:
                store.record_operation_step_intent(
                    operation_id, step_id=compensation_id, action="compensate_generated_service_file",
                    resource_ids=[installation_id], compensation=None,
                )
            removed = service_archive_manager.rollback_staged_generated_file(
                provider, operation_id, index, staged,
            )
            store.record_operation_step_result(
                operation_id, compensation_id,
                result={"provider_installation_id": installation_id, "relative_path": declaration["path"], "generated_file_removed": removed},
                status="compensated",
            )
            # Resolve a publication intent whose link may have completed before process loss.
            latest = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation_id)
            publish_step = next((item for item in latest["steps"] if item["step_id"] == publish_id), None)
            if publish_step is not None and publish_step["status"] == "intent":
                store.record_operation_step_result(operation_id, publish_id, status="compensated", result={"recovered": True})
            if stage_step["status"] == "intent":
                store.record_operation_step_result(operation_id, stage_id, status="compensated", result=staged)
            compensated.append(f"{installation_id}:{index}")
    return compensated


def publish_update_generated_service_provider_records_operation(
    store: InstallationManagerStateStore,
    operation_id: str,
) -> list[str]:
    """Publish retained Service provisioning metadata only after the graph commit."""
    operation = next((item for item in store.read_state()["operations"] if item["operation_id"] == operation_id), None)
    if operation is None or operation["operation_type"] != "update" or operation["commit_marker"] is not True:
        raise InstallationExecutionError("operation_not_committed", "Retained Service metadata publication requires a committed update.")
    published = []
    for reconciliation in operation["plan_snapshot"].get("generated_service_file_reconciliations", []):
        installation_id = reconciliation["provider_installation_id"]
        step_id = f"{_generated_service_step_prefix(installation_id)}_provider_record"
        latest = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation_id)
        step = next((item for item in latest["steps"] if item["step_id"] == step_id), None)
        current = next((item for item in store.read_state()["providers"] if item["installation_id"] == installation_id), None)
        if current is None:
            raise InstallationExecutionError("generated_service_provider_missing", "A retained Service provider disappeared after the update graph commit.")
        original_digest = reconciliation.get("provider_record_digest")
        desired_provisioning = reconciliation.get("provisioning")
        if not isinstance(desired_provisioning, dict):
            raise InstallationExecutionError("generated_service_provisioning_missing", "The update plan does not contain retained Service provisioning metadata.")
        desired = deepcopy(current)
        desired["provisioning"] = deepcopy(desired_provisioning)
        desired["updated_at"] = operation["created_at"]
        desired_digest = canonical_plan_digest(desired)
        current_digest = canonical_plan_digest(current)
        if step is not None and step["status"] == "completed":
            if current_digest != step["result"].get("provider_record_digest"):
                raise InstallationExecutionError("generated_service_provider_changed", "A committed Service provider changed after its metadata update was journaled.")
            published.append(installation_id)
            continue
        if current_digest not in {original_digest, desired_digest}:
            raise InstallationExecutionError("generated_service_provider_changed", "Retained Service provider metadata no longer matches the update plan.")
        if step is None:
            store.record_operation_step_intent(
                operation_id, step_id=step_id, action="publish_updated_service_provider_metadata",
                resource_ids=[installation_id], compensation=None,
            )
        if current_digest == original_digest:
            store.put_provider(desired)
        store.record_operation_step_result(
            operation_id, step_id,
            result={"provider_installation_id": installation_id, "provider_record_digest": desired_digest},
        )
        published.append(installation_id)
    return published


def finalize_update_generated_service_files_operation(
    store: InstallationManagerStateStore,
    operation_id: str,
    service_archive_manager: ServiceArchiveEnvironmentManager,
) -> list[str]:
    """Remove operation-owned generated-file staging links after the update commits."""
    operation = next((item for item in store.read_state()["operations"] if item["operation_id"] == operation_id), None)
    if operation is None or operation["operation_type"] != "update" or operation["commit_marker"] is not True:
        raise InstallationExecutionError("operation_not_committed", "Generated Service finalization requires a committed update.")
    completed = []
    for reconciliation in operation["plan_snapshot"].get("generated_service_file_reconciliations", []):
        installation_id = reconciliation["provider_installation_id"]
        for index, declaration in enumerate(reconciliation["generated_files"]):
            step_id = f"{_generated_service_step_prefix(installation_id)}_{index}_finalize"
            latest = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation_id)
            step = next((item for item in latest["steps"] if item["step_id"] == step_id), None)
            if step is not None and step["status"] == "completed":
                continue
            if step is None:
                store.record_operation_step_intent(
                    operation_id, step_id=step_id, action="finalize_generated_service_file",
                    resource_ids=[installation_id], compensation=None,
                )
            stage_step_id = f"generated_service_{installation_id}_{index}_stage"
            stage_step = next((item for item in latest["steps"] if item["step_id"] == stage_step_id), None)
            staged_record = stage_step["result"] if stage_step is not None and stage_step["status"] == "completed" else None
            removed = service_archive_manager.finalize_staged_generated_file(
                operation_id, installation_id, index, staged_record,
            )
            store.record_operation_step_result(
                operation_id, step_id,
                result={"provider_installation_id": installation_id, "relative_path": declaration["path"], "staging_file_removed": removed},
            )
            completed.append(f"{installation_id}:{index}")
    return completed


def recover_package_update_postcommit_operation(
    store, operation_id, registry, *, managed_root=None,
    environment_manager=None, service_archive_manager=None,
):
    """Complete registry publication and predecessor cleanup after a committed update."""
    state = store.read_state()
    operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
    if operation is None or operation["operation_type"] != "update" or operation["phase"] not in {"committed", "activation_pending", "cleanup_pending"} or operation["commit_marker"] is not True:
        raise InstallationExecutionError("operation_not_committed", "Recovery requires a committed package update.")
    body, digest = operation["plan_snapshot"], operation["plan_digest"]
    if not isinstance(body, dict) or body.get("operation_type") != "update" or canonical_plan_digest(body) != digest:
        raise InstallationExecutionError("invalid_plan_snapshot", "The committed update plan snapshot is invalid.")
    package = body.get("package")
    if not isinstance(package, dict) or set(package) != {"plugin_id", "version"}:
        raise InstallationExecutionError("invalid_package_target", "The committed update package identity is invalid.")
    plugin_id, version = package["plugin_id"], package["version"]
    steps = {step["step_id"]: step for step in operation["steps"]}
    publication, graph, predecessor, quarantine = (steps.get(key) for key in (
        "replacement_package_directory_publication", "manager_graph_commit",
        "package_predecessor_identity", "replacement_predecessor_quarantine",
    ))
    if any(step is None or step["status"] != "completed" for step in (publication, graph, predecessor, quarantine)):
        raise InstallationExecutionError("update_commit_not_journaled", "Committed update publication and predecessor identities are incomplete.")
    published = publication["result"]
    replacement_id = published.get("directory_identity")
    old_id = predecessor["result"].get("directory_identity")
    quarantine_result = quarantine["result"]
    if published.get("plugin_id") != plugin_id or published.get("plugin_version") != version or published.get("location") != plugin_id or not isinstance(replacement_id, list) or len(replacement_id) != 3 or not isinstance(old_id, list) or len(old_id) != 3 or quarantine_result.get("directory_identity") != old_id or quarantine_result.get("location") != published.get("predecessor_quarantine"):
        raise InstallationExecutionError("update_identity_not_journaled", "Committed update directory identities are invalid.")
    recorded_root = published.get("managed_root")
    if not isinstance(recorded_root, str) or not Path(recorded_root).is_absolute():
        raise InstallationExecutionError("managed_root_not_journaled", "The committed update managed root is unavailable.")
    root = Path(managed_root).expanduser().absolute() if managed_root is not None else Path(recorded_root)
    if root != Path(recorded_root):
        raise InstallationExecutionError("managed_root_mismatch", "The supplied managed root differs from the journaled update root.")
    target = root / plugin_id
    try:
        root_info, target_info = root.lstat(), target.lstat()
    except OSError as exc:
        raise InstallationExecutionError("published_package_unavailable", "The committed replacement package is unavailable.") from exc
    identity = (target_info.st_dev, target_info.st_ino, stat.S_IFMT(target_info.st_mode))
    if stat.S_ISLNK(root_info.st_mode) or not stat.S_ISDIR(root_info.st_mode) or stat.S_ISLNK(target_info.st_mode) or not stat.S_ISDIR(target_info.st_mode) or identity != tuple(replacement_id):
        raise InstallationExecutionError("published_package_identity_mismatch", "The canonical package is not the committed replacement directory.")
    quarantine_name = quarantine_result.get("location")
    if not isinstance(quarantine_name, str) or not quarantine_name or Path(quarantine_name).name != quarantine_name or quarantine_name in {".", ".."}:
        raise InstallationExecutionError("invalid_predecessor_quarantine", "The predecessor quarantine location is invalid.")
    quarantine_path = root / quarantine_name

    registry_step_id = "plugin_registry_update"
    registry_step = steps.get(registry_step_id)
    try:
        entry = registry.get_entry(plugin_id)
    except PluginRegistryError as exc:
        raise InstallationExecutionError("registry_unavailable", "The PluginRegistry could not be read.") from exc
    if entry is None:
        raise InstallationExecutionError("registry_entry_missing", "A package update requires its existing registry entry.")
    if entry.install_dir != plugin_id:
        raise InstallationExecutionError("registry_conflict", "Registry install directory does not match the committed package update.")
    if registry_step is not None and registry_step["status"] == "completed":
        if entry.plugin_version != version:
            raise InstallationExecutionError("registry_journal_mismatch", "Registry update is journaled but the registry still has the old version.")
    else:
        if registry_step is None:
            store.record_operation_step_intent(operation_id, step_id=registry_step_id, action="update_installed_package_registry_entry", compensation=None)
        try:
            if entry.plugin_version != version:
                entry = registry.update_installation(plugin_id, version)
            store.record_operation_step_result(operation_id, registry_step_id, result={
                "plugin_id": entry.plugin_id, "plugin_version": entry.plugin_version,
                "install_dir": entry.install_dir, "installed_at": entry.installed_at,
            })
        except Exception as exc:
            raise InstallationExecutionError("registry_update_pending", "The committed package update needs registry recovery.") from exc

    publish_update_generated_service_provider_records_operation(store, operation_id)
    cleanup_removed_package_update_providers(
        store,
        operation_id,
        environment_manager=environment_manager,
        service_archive_manager=service_archive_manager,
    )
    finalize_update_generated_service_files_operation(
        store, operation_id, service_archive_manager or ServiceArchiveEnvironmentManager(),
    )

    latest = store.read_state()
    latest_op = next(item for item in latest["operations"] if item["operation_id"] == operation_id)
    cleanup_id = "replacement_predecessor_finalization"
    cleanup = next((step for step in latest_op["steps"] if step["step_id"] == cleanup_id), None)
    if cleanup is not None and cleanup["status"] == "completed":
        return entry
    if cleanup is None:
        store.record_operation_step_intent(operation_id, step_id=cleanup_id, action="finalize_committed_package_predecessor", compensation=None)
    try:
        try:
            info = quarantine_path.lstat()
        except FileNotFoundError:
            info = None
        if info is not None:
            old_identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode) or old_identity != tuple(old_id):
                raise InstallationExecutionError("predecessor_identity_mismatch", "Quarantine is not the exact predecessor directory.")
            shutil.rmtree(quarantine_path)
        store.record_operation_step_result(operation_id, cleanup_id, result={"location": quarantine_name, "directory_removed": info is not None})
    except Exception as exc:
        if isinstance(exc, InstallationExecutionError):
            raise
        raise InstallationExecutionError("predecessor_finalization_pending", "The committed predecessor could not be finalized.") from exc
    return entry


def recover_pending_package_update_operations(
    store, registry, *, managed_root=None,
    environment_manager=None, service_archive_manager=None,
):
    """Resume committed updates with registry or predecessor cleanup still pending."""
    state = store.read_state()
    candidates = []
    for operation in state["operations"]:
        if operation["operation_type"] != "update" or operation["phase"] not in {"committed", "activation_pending", "cleanup_pending"} or operation["commit_marker"] is not True:
            continue
        steps = {step["step_id"]: step for step in operation["steps"]}
        provider_cleanup_ids = [
            f"removed_provider_cleanup_{installation_id}"
            for installation_id in operation["plan_snapshot"].get("remove_provider_installation_ids", [])
        ]
        generated_finalize_ids = [
            f"{_generated_service_step_prefix(item['provider_installation_id'])}_{index}_finalize"
            for item in operation["plan_snapshot"].get("generated_service_file_reconciliations", [])
            for index, _declaration in enumerate(item.get("generated_files", []))
        ]
        generated_provider_ids = [
            f"{_generated_service_step_prefix(item['provider_installation_id'])}_provider_record"
            for item in operation["plan_snapshot"].get("generated_service_file_reconciliations", [])
        ]
        required_steps = [
            "plugin_registry_update", *provider_cleanup_ids, *generated_provider_ids,
            *generated_finalize_ids, "replacement_predecessor_finalization",
        ]
        if any(steps.get(key) is None or steps[key]["status"] != "completed" for key in required_steps):
            candidates.append(operation["operation_id"])
    return [
        recover_package_update_postcommit_operation(
            store, item, registry, managed_root=managed_root,
            environment_manager=environment_manager,
            service_archive_manager=service_archive_manager,
        )
        for item in sorted(candidates)
    ]


def recover_pending_package_install_registry_operations(
    store: InstallationManagerStateStore,
    registry: PluginRegistry,
    *,
    managed_root: str | os.PathLike[str] | None = None,
) -> list[PluginRegistryEntry]:
    """Recover every committed package install awaiting registry publication.

    The journal is the source of truth for eligibility and deterministic
    operation ordering. Pre-commit, terminal, non-install, and already-published
    operations are left untouched. Each selected operation is delegated to the
    single-operation recovery path, which revalidates its durable identities.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(registry, PluginRegistry):
        raise InstallationExecutionError("invalid_registry", "A PluginRegistry is required.")

    state = store.read_state()
    candidates = []
    for operation in state["operations"]:
        if (
            operation["operation_type"] != "install"
            or operation["phase"] not in {"committed", "activation_pending", "cleanup_pending"}
            or operation["commit_marker"] is not True
        ):
            continue
        steps = {item["step_id"]: item for item in operation["steps"]}
        registry_step = steps.get("plugin_registry_publication")
        if registry_step is not None and registry_step["status"] == "completed":
            continue
        candidates.append(operation["operation_id"])

    recovered: list[PluginRegistryEntry] = []
    for operation_id in sorted(candidates):
        recovered.append(
            recover_package_install_registry_operation(
                store,
                operation_id,
                registry,
                managed_root=managed_root,
            )
        )
    return recovered




def recover_installation_manager_operations(
    store: InstallationManagerStateStore,
    registry: PluginRegistry,
    environment_manager: PythonProviderEnvironmentManager,
    *,
    managed_root: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """Run the currently supported journal recovery paths in stable order.

    Planned operations are left untouched because they have no side effects to
    resume. Applying/compensating installs are compensated pre-commit.
    Committed installs are never rolled back and instead resume registry
    publication. Component activation and deferred cleanup remain later
    post-commit phases.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationExecutionError("invalid_state_store", "An InstallationManagerStateStore is required.")
    if not isinstance(registry, PluginRegistry):
        raise InstallationExecutionError("invalid_registry", "A PluginRegistry is required.")
    if not isinstance(environment_manager, PythonProviderEnvironmentManager):
        raise InstallationExecutionError("invalid_environment_manager", "A PythonProviderEnvironmentManager is required.")

    initial = store.read_state()
    precommit_ids = sorted(
        item["operation_id"]
        for item in initial["operations"]
        if item["operation_type"] in {"install", "update"}
        and item["phase"] in {"applying", "compensating"}
        and item["commit_marker"] is False
    )
    compensated: list[str] = []
    for operation_id in precommit_ids:
        recover_precommit_package_install_operation(
            store,
            operation_id,
            environment_manager,
            managed_root=managed_root,
        )
        compensated.append(operation_id)

    registry_entries = recover_pending_package_install_registry_operations(
        store,
        registry,
        managed_root=managed_root,
    )
    registry_entries.extend(recover_pending_package_update_operations(
        store, registry, managed_root=managed_root,
        environment_manager=environment_manager,
        service_archive_manager=ServiceArchiveEnvironmentManager(),
    ))
    return {
        "compensated_operation_ids": compensated,
        "registry_entries": registry_entries,
    }



__all__ = [
    "InstallationExecutionError",
    "StagedPythonProviderInstallation",
    "PublishedPythonProviderInstallation",
    "PublishedPackageInstallation",
    "publish_package_install_operation",
    "commit_package_install_graph_operation",
    "published_package_replacement_handle",
    "commit_package_update_graph_operation",
    "publish_package_install_registry_operation",
    "recover_package_install_registry_operation",
    "cleanup_removed_package_update_providers",
    "reconcile_update_generated_service_files_operation",
    "publish_update_generated_service_provider_records_operation",
    "compensate_update_generated_service_files_operation",
    "finalize_update_generated_service_files_operation",
    "recover_package_update_postcommit_operation",
    "recover_pending_package_update_operations",
    "compensate_package_install_publication_operation",
    "compensate_package_install_staging_operation",
    "compensate_package_replacement_operation",
    "compensate_python_provider_staging_operation",
    "compensate_python_provider_publication_operation",
    "recover_precommit_package_install_operation",
    "recover_pending_package_install_registry_operations",
    "recover_installation_manager_operations",
    "execute_package_install_operation",
    "execute_package_update_operation",
    "publish_python_provider_installation_operation",
    "load_package_python_provider_lockfile",
    "stage_package_install_operation",
    "stage_package_replacement_operation",
    "publish_package_replacement_operation",
    "stage_python_provider_installation_operation",
    "stage_service_archive_provider_installation_operation",
    "publish_service_archive_provider_installation_operation",
    "compensate_service_archive_staging_operation",
    "compensate_service_archive_publication_operation",
]