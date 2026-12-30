"""Shared local Toolbox package installation service.

This service owns package-install planning and journaled execution for every
application surface. HTTP handlers and the CLI are adapters only.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import sys
from typing import Callable

from .discovery import discover_installed_plugins
from .installation_manager_api import (
    bootstrap_registered_provider_graph,
    build_inspected_package_install_plan,
)
from .installation_manager_execution import (
    InstallationExecutionError,
    execute_package_install_operation,
    recover_installation_manager_operations,
)
from .installation_manager_lock import installation_manager_operation_lock
from .installation_manager_state import (
    InstallationManagerStateError,
    InstallationManagerStateStore,
)
from .package import PackageInspectionError, inspect_package
from .python_artifact_cache import PythonArtifactCache
from .python_provider_environment import PythonProviderEnvironmentManager
from .registry import PluginRegistry
from .transaction import PluginInstallTransactionError
from .installation import PackageInstallationError, default_plugin_root


MAX_PLUGIN_PACKAGE_BYTES = 16 * 1024 * 1024


class PackageManagementServiceError(ValueError):
    """A package-management request could not be completed."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class PackageManagementService:
    """Perform journaled package installation without an HTTP/API process."""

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
