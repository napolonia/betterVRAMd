"""Application-owned Bubblewrap launcher for local Integration subprocesses."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import os
from pathlib import Path

from .bubblewrap import build_integration_bubblewrap_command
from .integration_launch import IntegrationLaunchSpec
from .integration_process import IntegrationProcess, spawn_bubblewrap_integration
from .linux_sandbox import LinuxSandboxCapabilities, probe_linux_sandbox
from .sandbox_bootstrap import build_integration_sandbox_bootstrap_argv
from .sandbox_policy import SandboxPolicy


class LinuxIntegrationLaunchError(RuntimeError):
    """A trusted local Integration could not be launched safely."""


class LinuxBubblewrapIntegrationLauncher:
    """Launch a trusted Python Integration script under existing Linux controls."""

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
            bootstrap = build_integration_sandbox_bootstrap_argv(
                launch_spec,
                policy,
                application_package=self._application_package,
                runtime_roots=self._runtime_roots,
            )
            return build_integration_bubblewrap_command(
                self._capabilities.bubblewrap_path,
                launch_spec,
                policy,
                runtime_roots=self._runtime_roots,
                application_package=self._application_package,
                bootstrap_argv=bootstrap,
                environment=environment,
            )
        except Exception as exc:
            raise LinuxIntegrationLaunchError(
                f"Integration sandbox command could not be prepared: {exc}"
            ) from exc

    def launch(
        self,
        launch_spec: IntegrationLaunchSpec,
        policy: SandboxPolicy,
        *,
        environment: Mapping[str, str] | None = None,
    ) -> IntegrationProcess:
        command = self.build_command(
            launch_spec, policy, environment=environment
        )
        try:
            return spawn_bubblewrap_integration(
                command,
                environment={},
                cwd="/",
            )
        except Exception as exc:
            raise LinuxIntegrationLaunchError(
                f"Integration subprocess could not be started: {exc}"
            ) from exc


__all__ = [
    "LinuxBubblewrapIntegrationLauncher",
    "LinuxIntegrationLaunchError",
]
