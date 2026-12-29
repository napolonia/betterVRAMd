"""Application-owned Bubblewrap launcher for local Integration subprocesses."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any
import os
from pathlib import Path

from .bubblewrap import build_integration_bubblewrap_command
from .integration_launch import IntegrationLaunchSpec
from .integration_process import IntegrationProcess, spawn_bubblewrap_integration
from .linux_launcher import spawn_bubblewrap_plugin
from .credential_channel import deliver_integration_credentials
from .integration_config import ResolvedIntegrationCredentials
from .integrations import IntegrationInstanceRef
from .linux_sandbox import LinuxSandboxCapabilities, probe_linux_sandbox
from .sandbox_bootstrap import build_integration_sandbox_bootstrap_argv
from .sandbox_policy import SandboxPolicy


class LinuxIntegrationLaunchError(RuntimeError):
    """A trusted local Integration could not be launched safely."""


class LinuxBubblewrapIntegrationLauncher:
    """Launch package-managed Services and instance-bound Integrations safely."""

    def __init__(
        self,
        *,
        application_package: str | os.PathLike[str],
        runtime_roots: Sequence[str | os.PathLike[str]],
        capabilities: LinuxSandboxCapabilities | None = None,
    ) -> None:
        report = capabilities if capabilities is not None else probe_linux_sandbox()
        if not isinstance(report, LinuxSandboxCapabilities) or not report.ready_for_backend:
            raise LinuxIntegrationLaunchError(
                "Linux sandbox prerequisites are unavailable; refusing to launch Integrations."
            )
        if not report.bubblewrap_path:
            raise LinuxIntegrationLaunchError("A trusted Bubblewrap executable is required.")
        self._capabilities = report
        self._application_package = Path(application_package)
        self._runtime_roots = tuple(Path(item) for item in runtime_roots)
        if not self._application_package.is_absolute():
            raise LinuxIntegrationLaunchError("Application package path must be absolute.")
        if not self._runtime_roots or any(not item.is_absolute() for item in self._runtime_roots):
            raise LinuxIntegrationLaunchError("At least one absolute runtime root is required.")

    @property
    def capabilities(self) -> LinuxSandboxCapabilities:
        return self._capabilities

    def build_command(
        self,
        launch_spec: IntegrationLaunchSpec,
        policy: SandboxPolicy,
        *,
        environment: Mapping[str, str] | None = None,
        credential_fd: int | None = None,
        status_fd: int | None = None,
        instance_ref: IntegrationInstanceRef | None = None,
    ) -> tuple[str, ...]:
        if not isinstance(launch_spec, IntegrationLaunchSpec):
            raise LinuxIntegrationLaunchError("Integration launch specification is invalid.")
        if not isinstance(policy, SandboxPolicy):
            raise LinuxIntegrationLaunchError("Integration sandbox policy is invalid.")
        if policy.process_execution:
            raise LinuxIntegrationLaunchError(
                "Integration subprocess execution is not granted by this launcher."
            )
        try:
            if credential_fd is not None and not isinstance(instance_ref, IntegrationInstanceRef):
                raise LinuxIntegrationLaunchError("A selected Integration instance is required for credential delivery.")
            bootstrap = build_integration_sandbox_bootstrap_argv(
                launch_spec,
                policy,
                application_package=self._application_package,
                runtime_roots=self._runtime_roots,
                credential_fd=credential_fd,
                plugin_id="" if instance_ref is None else instance_ref.component.plugin_id,
                component_id="" if instance_ref is None else instance_ref.component.component_id,
                instance_id="" if instance_ref is None else instance_ref.instance_id,
            )
            return build_integration_bubblewrap_command(
                self._capabilities.bubblewrap_path,
                launch_spec,
                policy,
                runtime_roots=self._runtime_roots,
                application_package=self._application_package,
                bootstrap_argv=bootstrap,
                environment=environment,
                credential_fd=credential_fd,
                status_fd=status_fd,
                plugin_id="" if instance_ref is None else instance_ref.component.plugin_id,
                component_id="" if instance_ref is None else instance_ref.component.component_id,
                instance_id="" if instance_ref is None else instance_ref.instance_id,
            )
        except Exception as exc:
            raise LinuxIntegrationLaunchError(
                f"Integration sandbox command could not be prepared: {exc}"
            ) from exc

    def launch_service(
        self,
        launch_spec: IntegrationLaunchSpec,
        policy: SandboxPolicy,
        *,
        environment: Mapping[str, str] | None = None,
    ) -> IntegrationProcess:
        """Launch a package-managed Service without Integration credential IPC."""
        try:
            command = self.build_command(
                launch_spec,
                policy,
                environment=environment,
            )
            return spawn_bubblewrap_integration(
                command,
                environment={},
                cwd="/",
            )
        except Exception as exc:
            if isinstance(exc, LinuxIntegrationLaunchError):
                raise
            raise LinuxIntegrationLaunchError(
                f"Managed Service subprocess could not be started securely: {exc}"
            ) from exc

    def launch(
        self,
        launch_spec: IntegrationLaunchSpec,
        policy: SandboxPolicy,
        *,
        environment: Mapping[str, str] | None = None,
        credentials: Any = None,
    ) -> IntegrationProcess:
        """Launch an Integration, requiring its resolved instance credentials."""
        if not isinstance(credentials, ResolvedIntegrationCredentials) or not isinstance(
            credentials.instance_ref, IntegrationInstanceRef
        ):
            raise LinuxIntegrationLaunchError(
                "A resolved instance-bound credential bundle is required for Integration startup."
            )
        instance_ref = credentials.instance_ref
        plugin_id = instance_ref.component.plugin_id
        try:
            launched = spawn_bubblewrap_plugin(
                plugin_id,
                lambda credential_fd, status_fd: self.build_command(
                    launch_spec,
                    policy,
                    environment=environment,
                    credential_fd=credential_fd,
                    status_fd=status_fd,
                    instance_ref=instance_ref,
                ),
                environment={},
                cwd="/",
            )
            process = IntegrationProcess(
                launched.process,
                launched.diagnostic_stream,
                launched.parent_guard_thread,
                credential_channel=launched.credential_channel,
                status_fd=launched.status_fd,
                plugin_pid=launched.plugin_pid,
            )
            try:
                deliver_integration_credentials(
                    credentials,
                    launched.credential_channel,
                    expected_pid=launched.plugin_pid,
                )
                process.credential_channel = None
            except Exception:
                try:
                    if process.poll() is None:
                        process.terminate(timeout=2.0)
                except Exception:
                    try:
                        process.process.kill()
                        process.process.wait(timeout=2.0)
                    except Exception:
                        pass
                if process.poll() is not None:
                    process.close()
                raise
            return process
        except Exception as exc:
            # Credential delivery consumes the bundle on every path. If launch
            # failed before delivery, close it here as well.
            try:
                credentials.close()
            except Exception:
                pass
            if isinstance(exc, LinuxIntegrationLaunchError):
                raise
            raise LinuxIntegrationLaunchError(
                f"Integration subprocess could not be started securely: {exc}"
            ) from exc


__all__ = [
    "LinuxBubblewrapIntegrationLauncher",
    "LinuxIntegrationLaunchError",
]
