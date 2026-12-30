"""Shared local Toolbox package lifecycle service.

This service owns package-install planning and journaled execution for every
application surface. HTTP handlers and the CLI are adapters only.
"""
from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path
import stat
import sys
from typing import Callable

from .discovery import discover_installed_plugins
from .installation_manager_api import (
    bootstrap_registered_provider_graph,
    build_inspected_package_install_plan,
    build_inspected_package_update_plan,
)
from .installation_manager_plans import build_uninstall_preview_plan
from .installation_manager_resolver import ProviderResolutionError, compare_versions
from .installation_manager_execution import (
    execute_package_install_operation,
    execute_package_update_operation,
    recover_installation_manager_operations,
)
from .service_archive_environment import ServiceArchiveEnvironmentManager
from .installation_manager_lock import installation_manager_operation_lock
from .installation_manager_state import (
    InstallationManagerStateStore,
    manager_graph_snapshot_digest,
)
from .package import PackageInspectionError, inspect_package
from .python_artifact_cache import PythonArtifactCache
from .python_provider_environment import PythonProviderEnvironmentManager
from .registry import PluginRegistry, PluginRegistryError
from .installation import default_plugin_root


logger = logging.getLogger(__name__)

MAX_PLUGIN_PACKAGE_BYTES = 16 * 1024 * 1024


class PackageManagementServiceError(ValueError):
    """A package-management request could not be completed."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class PackageManagementService:
    """Perform journaled package lifecycle operations without an HTTP/API process."""

    def __init__(
        self,
        *,
        registry: PluginRegistry | None = None,
        plugin_root: str | os.PathLike[str] | None = None,
        state_store: InstallationManagerStateStore | None = None,
        python_executable: str | os.PathLike[str] | None = None,
        artifact_cache: PythonArtifactCache | None = None,
    ) -> None:
        self.registry = registry or PluginRegistry()
        self.plugin_root = Path(
            plugin_root if plugin_root is not None else default_plugin_root()
        ).expanduser().absolute()
        state_path = self.registry.path.parent / "installation_manager.json"
        self.state_store = state_store or InstallationManagerStateStore(state_path)
        self.python_executable = str(python_executable or sys.executable)
        self.artifact_cache = artifact_cache or PythonArtifactCache()

    def install_package(
        self,
        package_path: str | os.PathLike[str],
        *,
        progress_callback: Callable[[str], None] | None = None,
    ) -> dict[str, str]:
        """Validate, plan, journal, and install one package using shared stores."""
        source = Path(package_path).expanduser()
        try:
            info = source.lstat()
            if not source.is_file() or source.is_symlink():
                raise PackageManagementServiceError(
                    "invalid_package_source",
                    "Plugin package source must be a regular, non-linked file.",
                )
            if info.st_size < 1:
                raise PackageManagementServiceError(
                    "empty_package", "Plugin package file is empty."
                )
            if info.st_size > MAX_PLUGIN_PACKAGE_BYTES:
                raise PackageManagementServiceError(
                    "package_too_large", "Plugin package exceeds the 16 MiB upload limit."
                )
            package_bytes = source.read_bytes()
        except PackageManagementServiceError:
            raise
        except OSError as exc:
            raise PackageManagementServiceError(
                "package_source_unavailable",
                f"Unable to read plugin package file '{source}': {exc}",
            ) from exc
        if len(package_bytes) != info.st_size:
            raise PackageManagementServiceError(
                "package_source_changed",
                "Plugin package changed while it was being read.",
            )
        package_digest = hashlib.sha256(package_bytes).hexdigest()

        with installation_manager_operation_lock(self.state_store.path):
            self._recover_and_bootstrap()
            self._report(progress_callback, "Validating the package manifest and contents…")
            inspection = inspect_package(source)
            discovered = discover_installed_plugins(self.registry, self.plugin_root)
            installed_manifests = [
                (item.entry.plugin_id, item.manifest, item.status)
                for item in discovered.plugins
                if item.status == "installed" and isinstance(item.manifest, dict)
            ]
            self._report(progress_callback, "Resolving required providers and installation steps…")
            plan = build_inspected_package_install_plan(
                package_path=source,
                package_manifest=inspection.manifest,
                package_sha256=package_digest,
                installed_manifests=installed_manifests,
                state_snapshot=self.state_store.read_state(),
            )
            if not plan.get("executable"):
                raise PackageManagementServiceError(
                    "installation_plan_blocked",
                    "The package has dependencies that cannot currently be installed.",
                )
            self.state_store.create_operation_from_plan(plan)
            self._report(progress_callback, "Preparing the installation transaction…")
            transaction_result = execute_package_install_operation(
                self.state_store,
                plan,
                source,
                self.registry,
                PythonProviderEnvironmentManager(interpreter=self.python_executable),
                managed_root=self.plugin_root,
                artifact_cache=self.artifact_cache,
                progress_callback=progress_callback,
            )
            entry = transaction_result["registry_entry"]
            return {
                "id": entry.plugin_id,
                "version": entry.plugin_version,
                "installed_at": entry.installed_at,
                "status": "installed",
            }

    def update_package(
        self,
        plugin_id: str,
        package_path: str | os.PathLike[str],
        *,
        active_references: list[dict] | None = None,
    ):
        """Plan and execute a package update using the shared journaled manager."""
        source = Path(package_path).expanduser()
        try:
            info = source.lstat()
            if not source.is_file() or source.is_symlink():
                raise PackageManagementServiceError(
                    "invalid_package_source",
                    "Plugin package source must be a regular, non-linked file.",
                )
            if info.st_size < 1:
                raise PackageManagementServiceError(
                    "empty_package", "Plugin package file is empty."
                )
            if info.st_size > MAX_PLUGIN_PACKAGE_BYTES:
                raise PackageManagementServiceError(
                    "package_too_large", "Plugin package exceeds the 16 MiB upload limit."
                )
            package_bytes = source.read_bytes()
        except PackageManagementServiceError:
            raise
        except OSError as exc:
            raise PackageManagementServiceError(
                "package_source_unavailable",
                f"Unable to read plugin package file '{source}': {exc}",
            ) from exc
        if len(package_bytes) != info.st_size:
            raise PackageManagementServiceError(
                "package_source_changed",
                "Plugin package changed while it was being read.",
            )
        package_digest = hashlib.sha256(package_bytes).hexdigest()

        with installation_manager_operation_lock(self.state_store.path):
            self._recover_and_bootstrap()
            initial_entry = self.registry.get_entry(plugin_id)
            if initial_entry is None:
                raise PluginRegistryError(
                    "not_registered", "Plugin is not registered as installed."
                )
            inspection = inspect_package(source)
            package_plugin = inspection.manifest.get("plugin", {})
            if package_plugin.get("id") != plugin_id:
                raise PackageManagementServiceError(
                    "plugin_id_mismatch",
                    "Update package plugin id does not match the requested plugin.",
                )
            try:
                if compare_versions(package_plugin.get("version"), initial_entry.plugin_version) <= 0:
                    raise PackageManagementServiceError(
                        "version_not_newer",
                        "Update package version must be strictly newer than the installed version.",
                    )
            except ProviderResolutionError:
                raise

            discovery = discover_installed_plugins(self.registry, self.plugin_root)
            installed_manifests = [
                (item.entry.plugin_id, item.manifest, item.status)
                for item in discovery.plugins
                if item.status == "installed" and isinstance(item.manifest, dict)
            ]
            state = self.state_store.read_state()
            graph_snapshot = {
                key: state[key]
                for key in ("providers", "consumers", "resources", "user_intents")
            }
            removal_plan = build_uninstall_preview_plan(
                package_id=plugin_id,
                state_snapshot=graph_snapshot,
                active_references=active_references or [],
                provider_ownership=self._provider_ownership_snapshot(
                    state, target_plugin_id=plugin_id
                ),
            )
            if not removal_plan.get("executable"):
                codes = ", ".join(
                    item["code"] for item in removal_plan.get("blocking_issues", [])
                )
                raise PackageManagementServiceError(
                    "dependency_removal_blocked",
                    f"Package update is blocked by dependency ownership or active use: {codes}",
                )
            plan = build_inspected_package_update_plan(
                package_path=source,
                package_manifest=inspection.manifest,
                package_sha256=package_digest,
                installed_manifests=installed_manifests,
                state_snapshot=graph_snapshot,
                removal_plan=removal_plan,
            )
            if not plan.get("executable"):
                raise PackageManagementServiceError(
                    "installation_plan_blocked",
                    "The replacement package has dependencies that cannot currently be installed.",
                )
            self.state_store.create_operation_from_plan(plan)
            transaction_result = execute_package_update_operation(
                self.state_store,
                plan,
                source,
                self.registry,
                PythonProviderEnvironmentManager(interpreter=self.python_executable),
                managed_root=self.plugin_root,
                artifact_cache=self.artifact_cache,
                service_archive_manager=ServiceArchiveEnvironmentManager(),
            )
            return transaction_result["registry_entry"]

    def prepare_package_removal(
        self,
        plugin_id: str,
        *,
        data_policy: str = "retain",
        active_references: list[dict] | None = None,
    ):
        """Create a durable package-removal operation after a safe graph preview."""
        state = self.state_store.read_state()
        graph_snapshot = {
            key: state[key]
            for key in ("providers", "consumers", "resources", "user_intents")
        }
        plan = build_uninstall_preview_plan(
            package_id=plugin_id,
            state_snapshot=graph_snapshot,
            active_references=active_references or [],
            provider_ownership=self._provider_ownership_snapshot(
                state, target_plugin_id=plugin_id
            ),
            data_policy=data_policy,
        )
        if not plan["executable"]:
            codes = ", ".join(item["code"] for item in plan["blocking_issues"])
            raise PackageManagementServiceError(
                "dependency_removal_blocked",
                f"Package removal is blocked by dependency ownership or active use: {codes}",
            )
        operation = self.state_store.create_operation_from_plan(plan)
        self.state_store.transition_operation(operation["operation_id"], "applying")
        return state, plan, operation["operation_id"], manager_graph_snapshot_digest(state)

    def commit_package_removal_graph(
        self,
        *,
        plan: dict,
        operation_id: str,
        expected_graph_digest: str,
        quarantine_path: Path | None,
    ) -> None:
        """Commit dependency graph removal and journal its quarantine identity."""
        provider_ids = [
            item["provider_installation_id"]
            for item in plan["provider_decisions"]
            if item["action"] == "cleanup_eligible"
        ]
        resource_ids = [
            item["resource_id"]
            for item in plan["resource_decisions"]
            if item["action"] == "cleanup_eligible"
        ]
        removed_provider_ids = set(provider_ids)
        detach_resource_ids = [
            item["resource_id"]
            for item in plan["resource_decisions"]
            if item["provider_installation_id"] in removed_provider_ids
            and item["action"] != "cleanup_eligible"
        ]
        intent_ids = [
            item["resource_id"]
            for item in plan["resource_decisions"]
            if item["action"] == "cleanup_eligible"
            and any(
                intent["resource_id"] == item["resource_id"]
                for intent in self.state_store.read_state()["user_intents"]
            )
        ]
        edge_ids = [item["edge_id"] for item in plan["released_consumer_edges"]]
        try:
            quarantine_info = quarantine_path.lstat() if quarantine_path is not None else None
            quarantine_identity = (
                [
                    quarantine_info.st_dev,
                    quarantine_info.st_ino,
                    stat.S_IFMT(quarantine_info.st_mode),
                ]
                if quarantine_info is not None else None
            )
        except FileNotFoundError:
            quarantine_identity = None
        commit_step = {
            "step_id": "manager_graph_remove_commit",
            "action": "commit_manager_dependency_graph_removal",
            "resource_ids": [],
            "status": "completed",
            "result": {
                "package_id": plan["target"]["plugin_id"],
                "quarantine_path": str(quarantine_path) if quarantine_path is not None else None,
                "quarantine_identity": quarantine_identity,
                "data_policy": plan.get("data_policy", "retain"),
            },
            "compensation": None,
        }
        try:
            self.state_store.commit_remove_operation(
                operation_id,
                remove_consumer_edge_ids=edge_ids,
                remove_provider_installation_ids=provider_ids,
                remove_resource_ids=resource_ids,
                detach_resource_ids=detach_resource_ids,
                remove_user_intent_resource_ids=intent_ids,
                expected_graph_digest=expected_graph_digest,
                commit_step=commit_step,
            )
        except Exception:
            try:
                self.state_store.transition_operation(
                    operation_id, "failed", outcome="dependency_graph_commit_failed"
                )
            except Exception:
                logger.exception("Could not mark failed package removal operation")
            raise

    def _provider_ownership_snapshot(
        self, state: dict, *, target_plugin_id: str | None = None
    ) -> list[dict[str, str]]:
        """Resolve dependency-provider payload ownership from installed manifests."""
        discovery = discover_installed_plugins(self.registry, self.plugin_root)
        manifests = [
            (item.entry.plugin_id, item.manifest)
            for item in discovery.plugins
            if item.status == "installed"
            and isinstance(item.manifest, dict)
            and getattr(item, "entry", None) is not None
        ]
        ownership: list[dict[str, str]] = []
        for provider in state["providers"]:
            installation_id = provider["installation_id"]
            supplier_plugin_id = "unknown"
            supplier_component_id = "unknown"
            status = "unknown"
            if provider["kind"] == "python-runtime":
                supplier_plugin_id = "bettervramd"
                supplier_component_id = "runtime"
                status = "manager-owned"
            elif provider["kind"] == "integration":
                location = provider["location_id"]
                if location.startswith("packages/"):
                    candidate_id = location[len("packages/"):]
                    matches = [
                        (plugin_id, component)
                        for plugin_id, manifest in manifests
                        if plugin_id == candidate_id
                        for component in manifest.get("components", [])
                        if isinstance(component, dict)
                        and any(
                            declaration.get("id") == provider["provider_id"]
                            and declaration.get("version") == provider["provider_version"]
                            for declaration in component.get("provides", [])
                            if isinstance(declaration, dict)
                        )
                    ]
                    if candidate_id:
                        supplier_plugin_id = candidate_id
                        if len(matches) == 1:
                            supplier_component_id = matches[0][1]["id"]
                            status = "package-owned"
            elif provider["kind"] == "service":
                matches = [
                    (plugin_id, component)
                    for plugin_id, manifest in manifests
                    for component in manifest.get("components", [])
                    if isinstance(component, dict) and component.get("type") == "service"
                    and any(
                        declaration.get("id") == provider["provider_id"]
                        and declaration.get("version") == provider["provider_version"]
                        for declaration in component.get("provides", [])
                        if isinstance(declaration, dict)
                    )
                ]
                target_matches = [
                    item for item in matches
                    if target_plugin_id is not None and item[0] == target_plugin_id
                ]
                if len(matches) == 1:
                    supplier_plugin_id = matches[0][0]
                    supplier_component_id = matches[0][1]["id"]
                    status = "package-owned"
                elif target_matches:
                    supplier_plugin_id = target_plugin_id
                    supplier_component_id = (
                        target_matches[0][1]["id"] if len(target_matches) == 1 else "unknown"
                    )
            ownership.append({
                "provider_installation_id": installation_id,
                "supplier_plugin_id": supplier_plugin_id,
                "supplier_component_id": supplier_component_id,
                "ownership": status,
            })
        return ownership

    def _recover_and_bootstrap(self) -> None:
        provider_environment = PythonProviderEnvironmentManager(
            interpreter=self.python_executable
        )
        recover_installation_manager_operations(
            self.state_store,
            self.registry,
            provider_environment,
            managed_root=self.plugin_root,
        )
        discovery = discover_installed_plugins(self.registry, self.plugin_root)
        installed_manifests = [
            (item.entry.plugin_id, item.manifest, item.status)
            for item in discovery.plugins
            if item.status == "installed" and isinstance(item.manifest, dict)
        ]
        bootstrap_registered_provider_graph(
            installed_manifests=installed_manifests,
            store=self.state_store,
        )

    @staticmethod
    def _report(
        callback: Callable[[str], None] | None,
        message: str,
    ) -> None:
        if callable(callback):
            callback(message)


__all__ = [
    "MAX_PLUGIN_PACKAGE_BYTES",
    "PackageManagementService",
    "PackageManagementServiceError",
]
