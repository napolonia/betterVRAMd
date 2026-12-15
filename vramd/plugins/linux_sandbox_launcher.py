"""Concrete, fail-closed Linux Bubblewrap adapter for PluginProcessHost.

Application integration supplies a trusted resolver that maps an installed
plugin ID to its validated launch specification and application-owned paths.
No plugin-controlled path or interpreter is accepted by this adapter.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import os
from pathlib import Path
from typing import Any

from .bubblewrap import build_bubblewrap_command
from .host import PluginProcessConnection, SandboxedPluginLauncher
from .linux_launcher import LinuxPluginLaunchError, spawn_bubblewrap_plugin
from .linux_sandbox import LinuxSandboxCapabilities, probe_linux_sandbox
from .process_connection import LinuxPluginRPCConnection
from .runtime import PluginLaunchSpec
from .sandbox_bootstrap import build_sandbox_bootstrap_argv
from .sandbox_policy import SandboxPolicy


@dataclass(frozen=True, slots=True)
class LinuxPluginLaunchContext:
    """Trusted application-resolved inputs for one installed plugin."""

    launch_spec: PluginLaunchSpec
    application_package: str
    runtime_roots: tuple[str, ...]
    plugin_package: str
    plugin_data: str
    plugin_workspace: str
    environment: Mapping[str, str]


class LinuxBubblewrapPluginLauncher(SandboxedPluginLauncher):
    """Launch plugins through Bubblewrap, Landlock, seccomp, and PID-bound IPC.

    The resolver must read the authoritative installed registry/manifest and
    return only application-resolved paths. The adapter deliberately has no
    implicit default plugin root, data root, interpreter, or environment.
    """

    def __init__(
        self,
        resolver: Callable[[str], LinuxPluginLaunchContext],
        *,
        capabilities: LinuxSandboxCapabilities | None = None,
        connection_factory: Callable[[Any], PluginProcessConnection] = LinuxPluginRPCConnection,
    ) -> None:
        if not callable(resolver):
            raise TypeError("resolver must be callable.")
        report = capabilities if capabilities is not None else probe_linux_sandbox()
        if not isinstance(report, LinuxSandboxCapabilities) or not report.ready_for_backend:
            raise LinuxPluginLaunchError(
                "Linux sandbox prerequisites are unavailable; refusing to launch plugins."
            )
        if not report.bubblewrap_path:
            raise LinuxPluginLaunchError("A trusted Bubblewrap executable is required.")
        if not callable(connection_factory):
            raise TypeError("connection_factory must be callable.")
        self._resolver = resolver
        self._capabilities = report
        self._connection_factory = connection_factory

    @property
    def capabilities(self) -> LinuxSandboxCapabilities:
        return self._capabilities

    def _build_command(
        self,
        plugin_id: str,
        policy: SandboxPolicy,
        context: LinuxPluginLaunchContext,
        credential_fd: int,
    ) -> tuple[str, ...]:
        if not isinstance(context, LinuxPluginLaunchContext):
            raise LinuxPluginLaunchError("Plugin launch resolver returned an invalid context.")
        if not isinstance(context.launch_spec, PluginLaunchSpec):
            raise LinuxPluginLaunchError("Plugin launch context has no trusted launch specification.")
        if not isinstance(policy, SandboxPolicy):
            raise LinuxPluginLaunchError("Resolved sandbox policy is invalid.")
        if not isinstance(context.environment, Mapping):
            raise LinuxPluginLaunchError("Plugin environment must be an application-owned mapping.")

        # The bootstrap package itself must be visible inside Bubblewrap as a
        # read-only runtime mount, in addition to the interpreter's runtime.
        runtime_roots = tuple(dict.fromkeys(
            (str(Path(context.application_package)), *(str(Path(item)) for item in context.runtime_roots))
        ))
        bootstrap_argv = build_sandbox_bootstrap_argv(
            context.launch_spec,
            policy,
            application_package=context.application_package,
            runtime_roots=runtime_roots,
            plugin_id=plugin_id,
            credential_fd=credential_fd,
        )
        return build_bubblewrap_command(
            self._capabilities.bubblewrap_path,
            context.launch_spec,
            policy,
            runtime_roots=runtime_roots,
            plugin_package=context.plugin_package,
            plugin_data=context.plugin_data,
            plugin_workspace=context.plugin_workspace,
            environment=context.environment,
            credential_fd=credential_fd,
            bootstrap_argv=bootstrap_argv,
        )

    def launch(self, plugin_id: str, policy: SandboxPolicy) -> PluginProcessConnection:
        """Resolve trusted inputs, enforce the complete command, then spawn."""
        if not isinstance(plugin_id, str) or not plugin_id:
            raise ValueError("plugin_id must be a non-empty string.")
        if not isinstance(policy, SandboxPolicy):
            raise ValueError("policy must be a resolved SandboxPolicy.")
        try:
            context = self._resolver(plugin_id)
            if not isinstance(context, LinuxPluginLaunchContext):
                raise LinuxPluginLaunchError("Plugin launch resolver returned an invalid context.")
            environment = dict(context.environment)
            command_factory = lambda fd: self._build_command(plugin_id, policy, context, fd)
            launched = spawn_bubblewrap_plugin(
                plugin_id,
                command_factory,
                environment=environment,
                cwd="/",
            )
            try:
                return self._connection_factory(launched)
            except Exception:
                # The authenticated child must not survive a failed transport
                # adapter construction.
                try:
                    if launched.process.poll() is None:
                        launched.process.terminate()
                        try:
                            launched.process.wait(timeout=2.0)
                        except Exception:
                            launched.process.kill()
                            launched.process.wait(timeout=2.0)
                finally:
                    launched.close_channel()
                raise
        except LinuxPluginLaunchError:
            raise
        except Exception as exc:
            raise LinuxPluginLaunchError(
                f"Trusted Linux launch preparation failed for plugin {plugin_id!r}: {exc}"
            ) from exc


__all__ = ["LinuxBubblewrapPluginLauncher", "LinuxPluginLaunchContext"]
