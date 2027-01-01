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
from .configuration import PluginConfigStore
from .credentials import PluginCredentialError, PluginCredentialStore
from .uninstallation import PluginUninstallError, recover_committed_uninstall, uninstall_plugin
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
        config_store: PluginConfigStore | None = None,
        credential_store: PluginCredentialStore | None = None,
    ) -> None:
        self.registry = registry or PluginRegistry()
        self.plugin_root = Path(
            plugin_root if plugin_root is not None else default_plugin_root()
        ).expanduser().absolute()
        state_path = self.registry.path.parent / "installation_manager.json"
        self.state_store = state_store or InstallationManagerStateStore(state_path)
        self.python_executable = str(python_executable or sys.executable)
        self.artifact_cache = artifact_cache or PythonArtifactCache()
        self.config_store = config_store or PluginConfigStore(registry=self.registry)
        # Native credential access is initialized only when a delete-data
        # recovery actually needs it. Headless CLI sessions remain usable.
        self.credential_store = credential_store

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
            package_plugin = inspection.manifest.get("plugin", {})
            target_plugin_id = package_plugin.get("id") if isinstance(package_plugin, dict) else None
            if isinstance(target_plugin_id, str):
                self._ensure_no_pending_cleanup(target_plugin_id, allow_reinstall=True)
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
            self._ensure_no_pending_cleanup(plugin_id)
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
                blockers = []
                for item in removal_plan.get("blocking_issues", [])[:8]:
                    if not isinstance(item, dict):
                        continue
                    code = item.get("code", "unknown_blocker")
                    identity = (
                        item.get("provider_installation_id")
                        or item.get("resource_id")
                    )
                    message = item.get("message")
                    detail = str(code)
                    if isinstance(identity, str) and identity:
                        detail += f" [{identity}]"
                    if isinstance(message, str) and message:
                        detail += f": {message}"
                    blockers.append(detail[:384])
                if not blockers:
                    blockers.append("The dependency preview did not provide blocker details.")
                suffix = (
                    f" (and {len(removal_plan.get('blocking_issues', [])) - len(blockers)} more)"
                    if len(removal_plan.get("blocking_issues", [])) > len(blockers)
                    else ""
                )
                raise PackageManagementServiceError(
                    "dependency_removal_blocked",
                    "Package update is blocked by dependency ownership or active use: "
                    + "; ".join(blockers)
                    + suffix,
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
        """Create a durable package-removal operation after cleanup recovery."""
        self.recover_committed_plugin_removals()
        self._ensure_no_pending_cleanup(plugin_id)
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

    def uninstall_package(
        self,
        plugin_id: str,
        *,
        data_policy: str = "retain",
        active_references: list[dict] | None = None,
        release_service_dependencies: Callable[[str, str], None] | None = None,
    ) -> dict:
        """Execute the complete journaled uninstall and data-cleanup transaction.

        Runtime mutation exclusion and Integration mutation barriers are supplied
        by the calling application adapter. Package filesystem exclusion,
        dependency graph journaling, quarantine, registry mutation, and data
        cleanup are owned here and shared by every adapter.
        """
        if not isinstance(data_policy, str) or data_policy not in {"retain", "delete"}:
            raise PackageManagementServiceError(
                "invalid_data_policy", "Data policy must be 'retain' or 'delete'."
            )
        with installation_manager_operation_lock(self.state_store.path):
            removal_state = None
            operation_id = None
            try:
                self._recover_and_bootstrap()
                (
                    removal_state,
                    removal_plan,
                    operation_id,
                    graph_digest,
                ) = self.prepare_package_removal(
                    plugin_id,
                    data_policy=data_policy,
                    active_references=active_references,
                )

                def commit_dependency_graph(quarantine_path: Path | None) -> None:
                    self.commit_package_removal_graph(
                        plan=removal_plan,
                        operation_id=operation_id,
                        expected_graph_digest=graph_digest,
                        quarantine_path=quarantine_path,
                    )

                if data_policy == "delete" and self.credential_store is None:
                    try:
                        self.credential_store = PluginCredentialStore(registry=self.registry)
                    except Exception:
                        self.credential_store = None

                result = uninstall_plugin(
                    plugin_id,
                    self.plugin_root,
                    self.registry,
                    data_policy=data_policy,
                    config_store=self.config_store,
                    credential_store=self.credential_store,
                    before_registry_commit=commit_dependency_graph,
                )

                service_cleanup_failed = False
                if release_service_dependencies is not None:
                    service_consumers = {
                        edge["consumer"]["component_id"]
                        for edge in removal_state["consumers"]
                        if edge["consumer"]["plugin_id"] == plugin_id
                        and any(
                            provider["installation_id"] == edge["provider_installation_id"]
                            and provider["kind"] == "service"
                            for provider in removal_state["providers"]
                        )
                    }
                    for component_id in sorted(service_consumers):
                        try:
                            release_service_dependencies(plugin_id, component_id)
                        except Exception:
                            service_cleanup_failed = True
                            logger.exception(
                                "Managed Service release failed for removed Integration %s/%s",
                                plugin_id,
                                component_id,
                            )

                cleanup_pending = (
                    result.status == "removed_cleanup_pending"
                    or result.configuration_cleanup in {"pending", "failed"}
                    or result.credentials_cleanup in {"pending", "failed"}
                    or service_cleanup_failed
                )
                if cleanup_pending:
                    self.state_store.transition_operation(
                        operation_id,
                        "cleanup_pending",
                        pending_work=[{
                            "kind": "cleanup",
                            "resource_id": "pkg_" + plugin_id.replace(".", "_").replace("-", "_"),
                            "step_id": "manager_graph_remove_commit",
                        }],
                        outcome="package_removed_cleanup_pending",
                    )
                else:
                    self.state_store.transition_operation(
                        operation_id, "complete", outcome="package_removed"
                    )
                return {
                    "result": result,
                    "cleanup_pending": cleanup_pending,
                    "service_cleanup_failed": service_cleanup_failed,
                    "operation_id": operation_id,
                }
            except PluginUninstallError:
                if operation_id is not None:
                    try:
                        operation = next(
                            item for item in self.state_store.read_state()["operations"]
                            if item["operation_id"] == operation_id
                        )
                        if operation["phase"] == "committed":
                            self.state_store.transition_operation(
                                operation_id,
                                "cleanup_pending",
                                pending_work=[{
                                    "kind": "cleanup",
                                    "resource_id": "pkg_" + plugin_id.replace(".", "_").replace("-", "_"),
                                    "step_id": "manager_graph_remove_commit",
                                }],
                                outcome="registry_or_package_cleanup_pending",
                            )
                        elif operation["phase"] == "applying":
                            self.state_store.transition_operation(
                                operation_id, "failed", outcome="package_removal_failed"
                            )
                    except Exception:
                        logger.exception("Could not reconcile failed package removal journal")
                raise
            except Exception:
                if operation_id is not None:
                    try:
                        operation = next(
                            item for item in self.state_store.read_state()["operations"]
                            if item["operation_id"] == operation_id
                        )
                        if operation["phase"] == "applying":
                            self.state_store.transition_operation(
                                operation_id, "failed", outcome="package_removal_failed"
                            )
                    except Exception:
                        logger.exception("Could not reconcile failed package removal journal")
                raise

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

    def recover(self) -> list[dict[str, str]]:
        """Recover package journals and committed-removal cleanup independently of the API.

        The Installation Manager operation lock serializes this recovery with
        package transactions in other processes. Returned entries identify
        committed removals whose cleanup remains unresolved after recovery.
        """
        with installation_manager_operation_lock(self.state_store.path):
            self._recover_and_bootstrap()
            state = self.state_store.read_state()
        pending: list[dict[str, str]] = []
        for operation in state.get("operations", []):
            if (
                not isinstance(operation, dict)
                or operation.get("operation_type") != "remove"
                or not operation.get("commit_marker")
                or operation.get("phase") not in {"committed", "cleanup_pending"}
            ):
                continue
            plan = operation.get("plan_snapshot")
            target = plan.get("target") if isinstance(plan, dict) else None
            plugin_id = target.get("plugin_id") if isinstance(target, dict) else None
            pending.append({
                "operation_id": str(operation.get("operation_id", "unknown")),
                "plugin_id": plugin_id if isinstance(plugin_id, str) else "unknown",
                "phase": str(operation.get("phase", "unknown")),
            })
        return pending

    def ensure_package_cleanup_ready(self, plugin_id: str) -> None:
        """Fail closed when this package has unresolved committed-removal cleanup."""
        with installation_manager_operation_lock(self.state_store.path):
            self._ensure_no_pending_cleanup(plugin_id)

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
        self.recover_committed_plugin_removals()

    def _restore_registry_entry_from_install_journal(
        self,
        plugin_id: str,
        removal_created_at: str,
        operations: list[dict],
    ) -> bool:
        """Restore only a replacement proven by a later committed install journal."""
        try:
            if self.registry.get_entry(plugin_id) is not None:
                return True
            destination = self.plugin_root / plugin_id
            info = destination.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                return False
            directory_identity = [info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)]
        except FileNotFoundError:
            return False
        except Exception:
            logger.exception("Could not inspect replacement package directory for %s", plugin_id)
            return False

        candidates = sorted(
            (
                item for item in operations
                if item.get("operation_type") == "install"
                and item.get("commit_marker") is True
                and item.get("created_at", "") > removal_created_at
            ),
            key=lambda item: item.get("created_at", ""),
            reverse=True,
        )
        for operation in candidates:
            plan = operation.get("plan_snapshot")
            package = plan.get("package") if isinstance(plan, dict) else None
            if not isinstance(package, dict) or package.get("plugin_id") != plugin_id:
                continue
            steps = {
                item.get("step_id"): item
                for item in operation.get("steps", [])
                if isinstance(item, dict)
            }
            package_step = steps.get("package_directory_publication")
            graph_step = steps.get("manager_graph_commit")
            registry_step = steps.get("plugin_registry_publication")
            package_result = (
                package_step.get("result")
                if isinstance(package_step, dict) and package_step.get("status") == "completed"
                else None
            )
            registry_result = (
                registry_step.get("result")
                if isinstance(registry_step, dict) and registry_step.get("status") == "completed"
                else None
            )
            if (
                not isinstance(package_result, dict)
                or not isinstance(graph_step, dict)
                or graph_step.get("status") != "completed"
                or not isinstance(registry_result, dict)
                or package_result.get("plugin_id") != plugin_id
                or package_result.get("plugin_version") != package.get("version")
                or package_result.get("location") != plugin_id
                or package_result.get("directory_identity") != directory_identity
                or registry_result.get("plugin_id") != plugin_id
                or registry_result.get("plugin_version") != package.get("version")
                or registry_result.get("install_dir") != plugin_id
                or not isinstance(registry_result.get("installed_at"), str)
            ):
                continue
            try:
                self.registry.register_installation(
                    plugin_id, package["version"], installed_at=registry_result["installed_at"]
                )
            except Exception:
                logger.exception("Could not restore registry entry for journal-verified replacement %s", plugin_id)
                return False
            logger.warning(
                "Restored registry entry for %s from its committed install journal after recovery of an older uninstall.",
                plugin_id,
            )
            return True
        return False

    def recover_committed_plugin_removals(self) -> list[str]:
        """Retry committed uninstall cleanup without requiring the WebUI/API process."""
        state = self.state_store.read_state()
        pending_plugin_ids: list[str] = []
        for operation in state.get("operations", []):
            if (
                operation.get("operation_type") != "remove"
                or not operation.get("commit_marker")
                or operation.get("phase") not in {"committed", "cleanup_pending"}
            ):
                continue
            plan = operation.get("plan_snapshot")
            target = plan.get("target") if isinstance(plan, dict) else None
            plugin_id = target.get("plugin_id") if isinstance(target, dict) else None
            if not isinstance(plugin_id, str):
                logger.error("Committed package removal %s has no valid target identity", operation.get("operation_id"))
                continue
            steps = {
                item.get("step_id"): item
                for item in operation.get("steps", [])
                if isinstance(item, dict)
            }
            commit_step = steps.get("manager_graph_remove_commit")
            result = commit_step.get("result") if isinstance(commit_step, dict) else None
            if not isinstance(commit_step, dict) or commit_step.get("status") != "completed" or not isinstance(result, dict):
                logger.error("Committed package removal %s has no completed graph commit record", operation.get("operation_id"))
                continue
            try:
                recover_committed_uninstall(
                    plugin_id,
                    self.plugin_root,
                    self.registry,
                    quarantine_path=result.get("quarantine_path"),
                    quarantine_identity=result.get("quarantine_identity"),
                )
            except PluginUninstallError:
                pending_plugin_ids.append(plugin_id)
                logger.exception("Committed package removal recovery remains pending for %s", plugin_id)
                continue

            replacement_path = self.plugin_root / plugin_id
            replacement_present = replacement_path.exists() or replacement_path.is_symlink()
            if replacement_present and self.registry.get_entry(plugin_id) is None:
                self._restore_registry_entry_from_install_journal(
                    plugin_id, operation.get("created_at", ""), state.get("operations", [])
                )
            if replacement_present and plan.get("data_policy", "retain") == "delete":
                # The replacement shares the plugin-id configuration/credential
                # namespace. The old generation's delete-data request can no
                # longer be applied safely, so finalize it as superseded rather
                # than leaving a permanent cleanup_pending blocker.
                try:
                    self.state_store.transition_operation(
                        operation["operation_id"],
                        "complete",
                        pending_work=[],
                        outcome="package_removal_cleanup_superseded_by_reinstall",
                    )
                except Exception:
                    pending_plugin_ids.append(plugin_id)
                    logger.exception(
                        "Could not finalize superseded package removal for %s",
                        plugin_id,
                    )
                    continue
                logger.warning(
                    "Finalized old package removal for %s without deleting shared data: "
                    "a replacement installation now owns the same plugin identity, so "
                    "the old credential/configuration cleanup was superseded and retained.",
                    plugin_id,
                )
                continue

            cleanup_failed = False
            if plan.get("data_policy", "retain") == "delete":
                try:
                    self.config_store._delete_plugin_config_after_uninstall(plugin_id)
                except Exception:
                    cleanup_failed = True
                    logger.exception("Configuration cleanup recovery failed for %s", plugin_id)
                if self.credential_store is None:
                    try:
                        self.credential_store = PluginCredentialStore(registry=self.registry)
                    except Exception:
                        self.credential_store = None
                if self.credential_store is None:
                    cleanup_failed = True
                else:
                    try:
                        self.credential_store._delete_plugin_credentials_after_uninstall(plugin_id)
                    except PluginCredentialError as exc:
                        cleanup_failed = True
                        if exc.code in {"secure_store_unavailable", "secure_store_locked"}:
                            logger.warning("Credential cleanup for %s remains pending: %s", plugin_id, str(exc))
                        else:
                            logger.exception("Credential cleanup recovery failed for %s", plugin_id)
                    except Exception:
                        cleanup_failed = True
                        logger.exception("Credential cleanup recovery failed for %s", plugin_id)

            if cleanup_failed:
                pending_plugin_ids.append(plugin_id)
                try:
                    self.state_store.transition_operation(
                        operation["operation_id"],
                        "cleanup_pending",
                        pending_work=[{
                            "kind": "cleanup",
                            "resource_id": "pkg_" + plugin_id.replace(".", "_").replace("-", "_"),
                            "step_id": "manager_graph_remove_commit",
                        }],
                        outcome="package_removed_cleanup_pending",
                    )
                except Exception:
                    logger.exception("Could not retain pending package removal recovery for %s", plugin_id)
            else:
                try:
                    self.state_store.transition_operation(
                        operation["operation_id"],
                        "complete",
                        pending_work=[],
                        outcome="package_removal_recovered",
                    )
                except Exception:
                    logger.exception("Could not complete recovered package removal for %s", plugin_id)
        return pending_plugin_ids

    def _ensure_no_pending_cleanup(
        self,
        plugin_id: str,
        *,
        allow_reinstall: bool = False,
    ) -> None:
        """Prevent unsafe lifecycle changes while old package data cleanup is pending."""
        state = self.state_store.read_state()
        pending = []
        for operation in state.get("operations", []):
            if (
                operation.get("operation_type") != "remove"
                or not operation.get("commit_marker")
                or operation.get("phase") not in {"committed", "cleanup_pending"}
            ):
                continue
            plan = operation.get("plan_snapshot")
            target = plan.get("target") if isinstance(plan, dict) else None
            if isinstance(target, dict) and target.get("plugin_id") == plugin_id:
                pending.append(operation)
        if not pending:
            return

        # A fresh install may replace a package whose removal and quarantine
        # cleanup already committed, even if deleting its old config/credentials
        # is still pending (for example, because Secret Service is unavailable).
        # The old cleanup journal will be finalized as superseded once the new
        # package directory exists. Never allow this exception for update or
        # uninstall, or while the old package/quarantine removal is unresolved.
        if allow_reinstall:
            package_path = self.plugin_root / plugin_id
            package_absent = not package_path.exists() and not package_path.is_symlink()
            registry_absent = self.registry.get_entry(plugin_id) is None
            fully_removed_data_cleanup = all(
                operation.get("phase") == "cleanup_pending"
                and operation.get("outcome") == "package_removed_cleanup_pending"
                and isinstance(operation.get("plan_snapshot"), dict)
                and operation["plan_snapshot"].get("data_policy") == "delete"
                for operation in pending
            )
            if package_absent and registry_absent and fully_removed_data_cleanup:
                return

        latest = pending[-1]
        outcome = latest.get("outcome")
        if outcome == "package_removal_cleanup_superseded_by_reinstall":
            detail = "A replacement already shares the old package's configuration/credential namespace; automatic deletion is unsafe."
        else:
            detail = "The previous uninstall's configuration or credential cleanup could not be completed."
        raise PackageManagementServiceError(
            "cleanup_pending",
            f"Cannot change Plugin {plugin_id}: removal operation {latest.get('operation_id', 'unknown')} remains {latest.get('phase', 'pending')} ({detail}) Resolve the pending cleanup before updating or uninstalling this Plugin; a fresh install is only allowed after package removal has fully committed.",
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
