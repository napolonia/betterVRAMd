"""Concrete, fail-closed Linux Bubblewrap adapter for PluginProcessHost.

Application integration supplies a trusted resolver that maps an installed
plugin ID to its validated launch specification and application-owned paths.
No plugin-controlled path or interpreter is accepted by this adapter.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
import logging
import os
from pathlib import Path
import stat
from typing import Any

from .bubblewrap import build_bubblewrap_command
from .cgroup_v2 import CgroupV2ResourceScope
from .host import PluginProcessConnection, SandboxedPluginLauncher
from .linux_launcher import LinuxPluginLaunchError, spawn_bubblewrap_plugin
from .linux_sandbox import LinuxSandboxCapabilities, probe_linux_sandbox
from .process_connection import LinuxPluginRPCConnection
from .runtime import PluginLaunchSpec, resolve_plugin_launch_spec
from .registry import PluginRegistry
from .discovery import discover_installed_plugins
from .installation import default_plugin_root
from .sandbox_bootstrap import build_sandbox_bootstrap_argv
from .sandbox_policy import SandboxPolicy


logger = logging.getLogger(__name__)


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
    manifest: Mapping[str, Any] | None = None



class LinuxPluginLaunchContextResolver:
    """Resolve installed plugin launch inputs from trusted application state.

    The registry and managed installation root are authoritative. The installed
    manifest is re-read and validated by discovery; its runtime declaration is
    used only as a package-relative entrypoint. Interpreter, runtime mounts,
    application package, and private storage roots are supplied by the app.
    """

    def __init__(
        self,
        *,
        python_executable: str | os.PathLike[str],
        application_package: str | os.PathLike[str],
        runtime_roots: Sequence[str | os.PathLike[str]],
        plugin_root: str | os.PathLike[str] | None = None,
        data_root: str | os.PathLike[str],
        workspace_root: str | os.PathLike[str],
        registry: Any | None = None,
        environment: Mapping[str, str] | None = None,
    ) -> None:
        self._python_executable = self._absolute_path(python_executable, "Python executable")
        self._application_package = self._absolute_path(application_package, "application package")
        self._runtime_roots = tuple(
            self._absolute_path(item, "runtime root") for item in runtime_roots
        )
        self._plugin_root = self._absolute_path(
            plugin_root if plugin_root is not None else default_plugin_root(), "plugin root"
        )
        self._data_root = self._absolute_path(data_root, "plugin data root")
        self._workspace_root = self._absolute_path(workspace_root, "plugin workspace root")
        self._registry = registry if registry is not None else PluginRegistry()
        self._environment = dict(environment or {})
        if any(not isinstance(key, str) or not isinstance(value, str) for key, value in self._environment.items()):
            raise ValueError("Plugin environment must contain only string keys and values.")

    @staticmethod
    def _absolute_path(value: str | os.PathLike[str], label: str) -> Path:
        try:
            path = Path(value).expanduser()
        except (TypeError, ValueError, OSError) as exc:
            raise LinuxPluginLaunchError(f"{label} is not a valid path.") from exc
        if not path.is_absolute():
            raise LinuxPluginLaunchError(f"{label} must be an absolute path.")
        return path

    @staticmethod
    def _require_real_directory(path: Path, label: str) -> Path:
        try:
            absolute = path.absolute()
            resolved = absolute.resolve(strict=True)
            if resolved != absolute:
                raise LinuxPluginLaunchError(f"{label} must be a real, non-linked directory without symbolic-link or traversal components.")
            current = Path(absolute.anchor)
            for part in absolute.parts[1:]:
                current = current / part
                info = current.lstat()
                if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                    raise LinuxPluginLaunchError(f"{label} must contain only real directories.")
            return resolved
        except LinuxPluginLaunchError:
            raise
        except OSError as exc:
            raise LinuxPluginLaunchError(f"{label} is unavailable or could not be resolved safely: {exc}") from exc

    @classmethod
    def _ensure_directory_tree(cls, root: Path, label: str) -> Path:
        absolute = root.absolute()
        current = Path(absolute.anchor)
        for part in absolute.parts[1:]:
            current = current / part
            try:
                current.mkdir(mode=0o700)
            except FileExistsError:
                pass
            except OSError as exc:
                raise LinuxPluginLaunchError(f"{label} could not be prepared: {exc}") from exc
            cls._require_real_directory(current, label)
        return cls._require_real_directory(absolute, label)

    @classmethod
    def _ensure_private_child(cls, root: Path, plugin_id: str, label: str) -> Path:
        resolved_root = cls._ensure_directory_tree(root, label)
        child = resolved_root / plugin_id
        try:
            child.mkdir(mode=0o700)
        except FileExistsError:
            pass
        except OSError as exc:
            raise LinuxPluginLaunchError(f"{label} could not be prepared: {exc}") from exc
        resolved_child = cls._require_real_directory(child, f"{label} plugin directory")
        if resolved_child.parent != resolved_root:
            raise LinuxPluginLaunchError(f"{label} plugin directory escaped its managed root.")
        if os.name == "posix":
            try:
                os.chmod(resolved_child, 0o700)
            except OSError as exc:
                raise LinuxPluginLaunchError(f"{label} permissions could not be secured.") from exc
        return resolved_child

    def __call__(self, plugin_id: str) -> LinuxPluginLaunchContext:
        if not isinstance(plugin_id, str) or not plugin_id:
            raise LinuxPluginLaunchError("A valid plugin id is required.")
        try:
            discovery = discover_installed_plugins(self._registry, self._plugin_root)
        except Exception as exc:
            raise LinuxPluginLaunchError(f"Installed plugin registry could not be validated: {exc}") from exc
        matches = [item for item in discovery.plugins if item.plugin_id == plugin_id]
        if len(matches) != 1 or matches[0].status != "installed" or matches[0].manifest is None:
            raise LinuxPluginLaunchError(f"Plugin {plugin_id!r} is not a valid registered installation.")
        installed = matches[0]
        package = self._plugin_root / installed.entry.install_dir
        try:
            package_real = self._require_real_directory(package, "Installed plugin package")
            root_real = self._require_real_directory(self._plugin_root, "Managed plugin root")
            if package_real.parent != root_real:
                raise LinuxPluginLaunchError("Installed plugin package escaped the managed plugin root.")
            launch_spec = resolve_plugin_launch_spec(
                installed.manifest,
                install_dir=package_real,
                python_executable=self._python_executable,
            )
            app_package = self._require_real_directory(self._application_package, "Application package")
            runtime_root_paths = tuple(
                self._require_real_directory(item, "Python runtime root")
                for item in self._runtime_roots
            )
            # Both the venv entry path and its resolved base-interpreter target
            # must be inside application-owned, read-only runtime mounts. This
            # preserves pyvenv.cfg semantics without allowing an executable
            # symlink to escape the approved runtime view.
            interpreter_path = Path(launch_spec.executable)
            interpreter_target = interpreter_path.resolve(strict=True)
            if not any(interpreter_path.is_relative_to(root) for root in runtime_root_paths):
                raise LinuxPluginLaunchError(
                    "Application Python interpreter path is outside the configured runtime roots."
                )
            if not any(interpreter_target.is_relative_to(root) for root in runtime_root_paths):
                raise LinuxPluginLaunchError(
                    "Application Python interpreter target is outside the configured runtime roots."
                )
            runtime_roots = tuple(str(item) for item in runtime_root_paths)
            data = self._ensure_private_child(self._data_root, plugin_id, "Plugin data root")
            workspace = self._ensure_private_child(self._workspace_root, plugin_id, "Plugin workspace root")
        except LinuxPluginLaunchError:
            raise
        except Exception as exc:
            raise LinuxPluginLaunchError(f"Plugin launch context could not be resolved: {exc}") from exc
        return LinuxPluginLaunchContext(
            launch_spec=launch_spec,
            application_package=str(app_package),
            runtime_roots=runtime_roots,
            plugin_package=str(package_real),
            plugin_data=str(data),
            plugin_workspace=str(workspace),
            environment=dict(self._environment),
            manifest=installed.manifest,
        )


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
        cgroup_root: str | os.PathLike[str] | None = None,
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
        self._cgroup_root = Path(cgroup_root) if cgroup_root is not None else None
        if self._cgroup_root is not None and not self._cgroup_root.is_absolute():
            raise LinuxPluginLaunchError("Delegated cgroup root must be an absolute path.")

    @property
    def capabilities(self) -> LinuxSandboxCapabilities:
        return self._capabilities

    def _build_command(
        self,
        plugin_id: str,
        policy: SandboxPolicy,
        context: LinuxPluginLaunchContext,
        credential_fd: int,
        status_fd: int,
        *,
        cgroup_enforced: bool = False,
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
            status_fd=status_fd,
            bootstrap_argv=bootstrap_argv,
            cgroup_enforced=cgroup_enforced,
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
            limits = policy.resource_limits
            needs_cgroup = limits.memory_bytes is not None or limits.process_count is not None
            if needs_cgroup and self._cgroup_root is None:
                raise LinuxPluginLaunchError(
                    "Memory/process-count limits require an application-configured delegated cgroup v2 root."
                )
            resource_scope = (
                CgroupV2ResourceScope.create(self._cgroup_root, plugin_id, limits)
                if needs_cgroup else None
            )
            command_factory = lambda fd, status_fd: self._build_command(
                plugin_id, policy, context, fd, status_fd,
                cgroup_enforced=resource_scope is not None,
            )
            launched = spawn_bubblewrap_plugin(
                plugin_id,
                command_factory,
                # Keep plugin-approved variables out of the trusted Bubblewrap
                # process environment; they are applied only inside the sandbox.
                environment={},
                cwd="/",
                resource_scope=resource_scope,
                cgroup_helper_executable=context.launch_spec.executable if resource_scope is not None else None,
            )
            try:
                return self._connection_factory(launched)
            except Exception:
                # The authenticated child must not survive a failed transport
                # adapter construction.
                try:
                    if launched.process.poll() is None:
                        logger.warning(
                            "Plugin %s pid %s: sending SIGTERM because RPC connection setup failed",
                            plugin_id,
                            launched.process.pid,
                        )
                        launched.process.terminate()
                        try:
                            launched.process.wait(timeout=2.0)
                        except Exception:
                            logger.error(
                                "Plugin %s pid %s: sending SIGKILL after connection-setup SIGTERM timed out",
                                plugin_id,
                                launched.process.pid,
                            )
                            launched.process.kill()
                            launched.process.wait(timeout=2.0)
                    try:
                        launched.cleanup_resources()
                    except Exception:
                        pass
                finally:
                    launched.close_channel()
                raise
        except LinuxPluginLaunchError:
            raise
        except Exception as exc:
            raise LinuxPluginLaunchError(
                f"Trusted Linux launch preparation failed for plugin {plugin_id!r}: {exc}"
            ) from exc


__all__ = ["LinuxBubblewrapPluginLauncher", "LinuxPluginLaunchContext", "LinuxPluginLaunchContextResolver"]
