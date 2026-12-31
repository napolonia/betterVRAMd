"""Construction of sandboxed Managed Service process hosts.

This factory has no dependency on the HTTP API. The persistent runtime owner
and the API adapter can construct the same host from the canonical stores.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from vramd.plugins import (
    FilesystemAccess,
    FilesystemGrant,
    ManagedServiceHost,
    PythonProviderEnvironmentManager,
    SandboxPolicy,
    discover_installed_plugins,
)
from vramd.plugins.integration_launch import (
    resolve_integration_launch_spec,
    resolve_provider_backed_integration_launch_spec,
)
from vramd.plugins.integration_provider_resolution import resolve_integration_python_provider
from vramd.plugins.service_archive_environment import ServiceArchiveEnvironmentManager


def create_managed_service_host(
    provider: dict[str, Any],
    *,
    launcher: Any,
    state_store: Any,
    registry: Any,
    plugin_root: str | Path,
    config: Any,
    python_executable: str = sys.executable,
) -> ManagedServiceHost:
    """Resolve one committed Service provider into its sandboxed process host."""
    if launcher is None:
        raise RuntimeError("Managed Service sandbox launcher is unavailable.")
    state = state_store.read_state()
    installations = [
        item for item in state["providers"]
        if item["installation_id"] == provider.get("installation_id")
        and item["kind"] == "service"
        and item["lifecycle_state"] == "installed"
        and item["verification_status"] == "verified"
    ]
    if len(installations) != 1:
        raise RuntimeError("Committed Service provider installation is missing or ambiguous.")
    resources = [
        item for item in state["resources"]
        if item["provider_installation_id"] == provider["installation_id"]
        and item["kind"] == "service-instance"
    ]
    if len(resources) != 1:
        raise RuntimeError("Committed Service provider must have exactly one Service instance resource.")

    discovered = discover_installed_plugins(registry, plugin_root)
    candidates = []
    source_artifact = provider.get("source", {}).get("artifact")
    source_plugin_id = (
        source_artifact.split("@", 1)[0]
        if isinstance(source_artifact, str) and "@" in source_artifact
        else None
    )
    for installed in discovered.plugins:
        if installed.status != "installed" or not isinstance(installed.manifest, dict):
            continue
        if source_plugin_id is not None and installed.plugin_id != source_plugin_id:
            continue
        for component in installed.manifest.get("components", []):
            if not isinstance(component, dict) or component.get("type") != "service":
                continue
            if any(
                declaration.get("id") == provider["provider_id"]
                and declaration.get("version") == provider["provider_version"]
                for declaration in component.get("provides", [])
                if isinstance(declaration, dict)
            ):
                candidates.append((installed, component))
    if len(candidates) != 1:
        raise RuntimeError("The Service provider's supplying package component is missing or ambiguous.")

    installed, component = candidates[0]
    package_root = Path(plugin_root) / installed.entry.install_dir
    service_source_root = ServiceArchiveEnvironmentManager().resolve_published(installations[0])
    resource = resources[0]
    data_root = Path(getattr(
        config, "plugin_data_directory",
        Path.home() / ".local/share/vramd/plugin-data",
    )).expanduser().absolute()

    def managed_path(location_id: str) -> Path:
        parts = location_id.split("/")
        if not location_id or any(part in {"", ".", ".."} for part in parts):
            raise RuntimeError("Service resource location is invalid.")
        path = data_root.joinpath(*parts)
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
        return path

    data_directory = managed_path(resource["data_location_id"])
    config_directory = managed_path(resource["config_location_id"])
    runtime_declaration = component.get("runtime")
    if not isinstance(runtime_declaration, dict):
        raise RuntimeError("Service component has no validated Python runtime declaration.")

    python_requirements = [
        item for item in component.get("requires", [])
        if isinstance(item, dict) and item.get("kind") == "python-runtime"
    ]
    provider_environment = None
    if python_requirements:
        if len(python_requirements) != 1:
            raise RuntimeError("Service component must declare exactly one Python runtime provider.")
        environment_manager = PythonProviderEnvironmentManager(interpreter=python_executable)
        resolved = resolve_integration_python_provider(
            plugin_id=installed.plugin_id,
            component=component,
            state_snapshot=state,
            environment_manager=environment_manager,
        )
        provider_environment = resolved.environment

    if provider_environment is not None:
        def launch_spec_factory(port: int):
            return resolve_provider_backed_integration_launch_spec(
                provider_environment=provider_environment,
                package_root=package_root,
                runtime=runtime_declaration,
                arguments=(
                    "--port", str(port),
                    "--data-dir", str(data_directory),
                    "--engine-dir", str(service_source_root),
                ),
            )
    else:
        def launch_spec_factory(port: int):
            return resolve_integration_launch_spec(
                executable=python_executable,
                package_root=package_root,
                runtime=runtime_declaration,
                arguments=(
                    "--port", str(port),
                    "--data-dir", str(data_directory),
                    "--engine-dir", str(service_source_root),
                ),
            )

    # The Integration launcher already mounts the installed package and
    # provider environment read-only. Grant only additional Service paths.
    filesystem = [
        FilesystemGrant(str(service_source_root), FilesystemAccess.READ_ONLY),
        FilesystemGrant(str(data_directory), FilesystemAccess.READ_WRITE),
        FilesystemGrant(str(config_directory), FilesystemAccess.READ_WRITE),
    ]
    policy = SandboxPolicy(
        filesystem=tuple(filesystem),
        network_access=True,
        process_execution=False,
    )
    return ManagedServiceHost(
        launcher=launcher,
        launch_spec_factory=launch_spec_factory,
        policy=policy,
    )
