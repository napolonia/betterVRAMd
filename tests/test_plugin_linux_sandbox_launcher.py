from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import json
import os
import shutil
import sys
import tempfile
import time
import zipfile

import pytest

from vramd.plugins.linux_sandbox import LinuxSandboxCapabilities, probe_linux_sandbox
from vramd.plugins.linux_sandbox_launcher import (
    LinuxBubblewrapPluginLauncher,
    LinuxPluginLaunchContext,
)
from vramd.plugins.runtime import PluginLaunchSpec
from vramd.plugins.sandbox_policy import default_sandbox_policy
from vramd.plugins.registry import PluginRegistry
from vramd.plugins.installation import install_package
from vramd.plugins.linux_sandbox_launcher import LinuxPluginLaunchContextResolver


def _directory(path: Path) -> Path:
    path.mkdir(parents=True)
    return path


def _context(root: Path) -> tuple[LinuxPluginLaunchContext, object]:
    app_package = _directory(root / "application" / "vramd")
    runtime = _directory(root / "runtime")
    executable = runtime / "python"
    executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    executable.chmod(0o700)
    package = _directory(root / "plugins" / "example.plugin")
    (package / "main.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    data = _directory(root / "data" / "example.plugin")
    workspace = _directory(root / "workspace" / "example.plugin")
    spec = PluginLaunchSpec(
        executable=str(executable),
        argv=(str(executable), "-I", "-B", str(package / "main.py")),
        cwd=str(package),
        entrypoint=str(package / "main.py"),
    )
    context = LinuxPluginLaunchContext(
        launch_spec=spec,
        application_package=str(app_package),
        runtime_roots=(str(runtime),),
        plugin_package=str(package),
        plugin_data=str(data),
        plugin_workspace=str(workspace),
        environment={},
    )
    policy = default_sandbox_policy(
        plugin_package=str(package),
        plugin_data=str(data),
        plugin_workspace=str(workspace),
    )
    return context, policy


def _capabilities(bwrap: Path) -> LinuxSandboxCapabilities:
    return LinuxSandboxCapabilities(
        platform="linux",
        bubblewrap_path=str(bwrap),
        bubblewrap_version="bubblewrap 0.11.1",
        namespace_probe_passed=True,
        landlock_abi=7,
        seccomp_library="libseccomp.so.2",
        cgroup2_controllers=("cpu", "memory", "pids"),
    )


def test_concrete_launcher_builds_bootstrap_with_inherited_credential_and_status_fds(tmp_path):
    bwrap = tmp_path / "bwrap"
    bwrap.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    bwrap.chmod(0o700)
    context, policy = _context(tmp_path)
    launcher = LinuxBubblewrapPluginLauncher(
        lambda plugin_id: context,
        capabilities=_capabilities(bwrap),
    )

    command = launcher._build_command("example.plugin", policy, context, 17, 18)

    assert command[0] == str(bwrap)
    assert command[command.index("--json-status-fd") + 1] == "18"
    assert "--preserve-fd" not in command
    assert command[-7] == "-c"
    assert "apply_landlock_policy(policy)" in command[-6]
    assert "load_seccomp_library()" in command[-6]
    assert "apply_seccomp_policy(" in command[-6]
    assert "library=seccomp_library" in command[-6]
    assert command[-1] == "17"
    assert "--unshare-net" in command
    assert "--ro-bind" in command


def test_concrete_launcher_fails_closed_when_prerequisites_are_missing(tmp_path):
    bwrap = tmp_path / "bwrap"
    bwrap.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    bwrap.chmod(0o700)
    unavailable = LinuxSandboxCapabilities(
        platform="linux",
        bubblewrap_path=str(bwrap),
        bubblewrap_version="bubblewrap 0.11.1",
        namespace_probe_passed=False,
        landlock_abi=7,
        seccomp_library="libseccomp.so.2",
        cgroup2_controllers=(),
        failure_code="required_namespaces_unavailable",
    )
    with pytest.raises(RuntimeError, match="prerequisites are unavailable"):
        LinuxBubblewrapPluginLauncher(lambda plugin_id: None, capabilities=unavailable)


def test_concrete_launcher_rejects_environment_not_allowed_by_policy(tmp_path):
    bwrap = tmp_path / "bwrap"
    bwrap.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    bwrap.chmod(0o700)
    context, policy = _context(tmp_path)
    context = LinuxPluginLaunchContext(
        launch_spec=context.launch_spec,
        application_package=context.application_package,
        runtime_roots=context.runtime_roots,
        plugin_package=context.plugin_package,
        plugin_data=context.plugin_data,
        plugin_workspace=context.plugin_workspace,
        environment={"HOME": "/tmp"},
    )
    launcher = LinuxBubblewrapPluginLauncher(
        lambda plugin_id: context,
        capabilities=_capabilities(bwrap),
    )
    with pytest.raises(ValueError, match="Environment contains"):
        launcher._build_command("example.plugin", policy, context, 17, 18)



def _install_runtime_plugin(tmp_path: Path, *, source: str = "raise SystemExit(0)\n"):
    root = tmp_path / "installed"
    archive_path = tmp_path / "sample.bvrplugin"
    payload = {
        "manifest_version": 1,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": "1.0.0"},
        "runtime": {"kind": "python", "entrypoint": "src/main.py"},
        "components": [{
            "id": "worker", "type": "tool", "name": "Worker",
            "description": "Run a task", "dependencies": [],
            "actions": [{
                "id": "run", "name": "Run", "description": "Run task",
                "permissions": [],
            }],
        }],
    }
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("manifest.json", json.dumps(payload))
        archive.writestr("src/main.py", source)
    installed = install_package(archive_path, root)
    registry = PluginRegistry(tmp_path / "config" / "registry.json")
    registry.register_installation(installed.plugin_id, installed.plugin_version)
    return root, registry, installed.install_dir


def test_registry_resolver_uses_installed_manifest_and_application_interpreter(tmp_path):
    root, registry, installed = _install_runtime_plugin(tmp_path)
    app = _directory(tmp_path / "application")
    runtime = _directory(tmp_path / "runtime")
    data_root = tmp_path / "private-data"
    workspace_root = tmp_path / "private-workspaces"
    resolver = LinuxPluginLaunchContextResolver(
        python_executable=sys.executable,
        application_package=app,
        runtime_roots=tuple(dict.fromkeys((Path(sys.prefix), Path(sys.base_prefix)))),
        plugin_root=root,
        data_root=data_root,
        workspace_root=workspace_root,
        registry=registry,
        environment={},
    )

    context = resolver("sample.plugin")

    assert context.launch_spec.executable == str(Path(sys.executable))
    assert context.launch_spec.entrypoint == str((installed / "src" / "main.py").resolve())
    assert context.plugin_package == str(installed.resolve())
    assert context.plugin_data == str((data_root / "sample.plugin").resolve())
    assert context.plugin_workspace == str((workspace_root / "sample.plugin").resolve())
    assert Path(context.plugin_data).stat().st_mode & 0o777 == 0o700
    assert Path(context.plugin_workspace).stat().st_mode & 0o777 == 0o700


def test_registry_resolver_rejects_interpreter_outside_runtime_roots(tmp_path):
    root, registry, _installed = _install_runtime_plugin(tmp_path)
    app = _directory(tmp_path / "application")
    runtime = _directory(tmp_path / "runtime")
    outside_interpreter = tmp_path / "python"
    try:
        outside_interpreter.symlink_to(Path(sys.executable).resolve())
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this platform")
    resolver = LinuxPluginLaunchContextResolver(
        python_executable=outside_interpreter,
        application_package=app,
        runtime_roots=(runtime,),
        plugin_root=root,
        data_root=tmp_path / "data",
        workspace_root=tmp_path / "workspace",
        registry=registry,
    )

    with pytest.raises(RuntimeError, match="outside the configured runtime roots"):
        resolver("sample.plugin")


def test_registry_resolver_rejects_unregistered_and_broken_plugins(tmp_path):
    root, registry, installed = _install_runtime_plugin(tmp_path)
    app = _directory(tmp_path / "application")
    runtime = _directory(tmp_path / "runtime")
    resolver = LinuxPluginLaunchContextResolver(
        python_executable=sys.executable,
        application_package=app,
        runtime_roots=(runtime,),
        plugin_root=root,
        data_root=tmp_path / "data",
        workspace_root=tmp_path / "workspace",
        registry=registry,
    )

    with pytest.raises(RuntimeError, match="not a valid registered installation"):
        resolver("unknown.plugin")
    (installed / "manifest.json").write_text('{"manifest_version":1}', encoding="utf-8")
    with pytest.raises(RuntimeError, match="not a valid registered installation"):
        resolver("sample.plugin")


def test_registry_resolver_rejects_symlinked_private_storage_root(tmp_path):
    root, registry, _installed = _install_runtime_plugin(tmp_path)
    app = _directory(tmp_path / "application")
    runtime = _directory(tmp_path / "runtime")
    actual = _directory(tmp_path / "actual-data")
    linked = tmp_path / "linked-data"
    try:
        linked.symlink_to(actual, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this platform")
    resolver = LinuxPluginLaunchContextResolver(
        python_executable=sys.executable,
        application_package=app,
        runtime_roots=tuple(dict.fromkeys((Path(sys.prefix), Path(sys.base_prefix)))),
        plugin_root=root,
        data_root=linked,
        workspace_root=tmp_path / "workspace",
        registry=registry,
    )

    with pytest.raises(RuntimeError, match="real, non-linked directory"):
        resolver("sample.plugin")



def test_launcher_keeps_plugin_environment_out_of_bubblewrap_process(tmp_path, monkeypatch):
    import vramd.plugins.linux_sandbox_launcher as launcher_module

    bwrap = tmp_path / "bwrap"
    bwrap.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    bwrap.chmod(0o700)
    context, policy = _context(tmp_path)
    context = LinuxPluginLaunchContext(
        launch_spec=context.launch_spec,
        application_package=context.application_package,
        runtime_roots=context.runtime_roots,
        plugin_package=context.plugin_package,
        plugin_data=context.plugin_data,
        plugin_workspace=context.plugin_workspace,
        environment={"LANG": "C"},
    )
    captured = {}
    launched = SimpleNamespace(
        process=SimpleNamespace(poll=lambda: None),
        close_channel=lambda: None,
    )

    def fake_spawn(plugin_id, command_factory, **kwargs):
        captured.update(kwargs)
        return launched

    monkeypatch.setattr(launcher_module, "spawn_bubblewrap_plugin", fake_spawn)
    launcher = LinuxBubblewrapPluginLauncher(
        lambda plugin_id: context,
        capabilities=_capabilities(bwrap),
        connection_factory=lambda process: object(),
    )

    assert launcher.launch("example.plugin", policy) is not None
    assert captured["environment"] == {}


def test_launcher_rejects_cgroup_limits_without_delegated_root(tmp_path, monkeypatch):
    import vramd.plugins.linux_sandbox_launcher as launcher_module
    from vramd.plugins.sandbox_policy import SandboxPolicy, SandboxResourceLimits

    bwrap = tmp_path / "bwrap"
    bwrap.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    bwrap.chmod(0o700)
    context, policy = _context(tmp_path)
    limited = SandboxPolicy(
        filesystem=policy.filesystem,
        resource_limits=SandboxResourceLimits(memory_bytes=1024 * 1024),
    )
    launcher = LinuxBubblewrapPluginLauncher(
        lambda plugin_id: context,
        capabilities=_capabilities(bwrap),
    )
    monkeypatch.setattr(
        launcher_module, "spawn_bubblewrap_plugin",
        lambda *args, **kwargs: pytest.fail("spawn must not occur without a delegated cgroup root"),
    )

    with pytest.raises(RuntimeError, match="delegated cgroup v2 root"):
        launcher.launch("example.plugin", limited)



def _real_bubblewrap_launcher(root: Path, source: str, capabilities, *, process_execution: bool = False):
    executable = Path(sys.executable).resolve()
    usr = Path("/usr")
    if not executable.is_relative_to(usr):
        pytest.skip("The test interpreter is not available beneath the trusted /usr runtime mount.")

    app_package = Path(__file__).resolve().parents[1] / "vramd"
    runtime_roots = [usr]
    for optional_root in (Path("/lib"), Path("/lib64")):
        if optional_root.exists() and not optional_root.is_symlink() and optional_root.is_dir():
            runtime_roots.append(optional_root)
    package = _directory(root / "plugin")
    entrypoint = package / "main.py"
    entrypoint.write_text(source, encoding="utf-8")
    data = _directory(root / "data")
    workspace = _directory(root / "workspace")
    spec = PluginLaunchSpec(
        executable=str(executable),
        argv=(str(executable), "-I", "-B", str(entrypoint)),
        cwd=str(package),
        entrypoint=str(entrypoint),
    )
    context = LinuxPluginLaunchContext(
        launch_spec=spec,
        application_package=str(app_package),
        runtime_roots=tuple(str(item) for item in runtime_roots),
        plugin_package=str(package),
        plugin_data=str(data),
        plugin_workspace=str(workspace),
        environment={},
    )
    policy = default_sandbox_policy(
        plugin_package=str(package),
        plugin_data=str(data),
        plugin_workspace=str(workspace),
    )
    if process_execution:
        from vramd.plugins.sandbox_policy import SandboxPolicy
        policy = SandboxPolicy(filesystem=policy.filesystem, process_execution=True)
    launcher = LinuxBubblewrapPluginLauncher(
        lambda plugin_id: context,
        capabilities=capabilities,
    )
    return launcher, policy, workspace, package


@pytest.mark.skipif(sys.platform != "linux", reason="Requires real Linux namespaces, Landlock, and seccomp")
def test_real_bubblewrap_enforces_filesystem_network_and_process_denials():
    capabilities = probe_linux_sandbox()
    if not capabilities.ready_for_backend:
        pytest.skip(f"Real Bubblewrap sandbox prerequisites unavailable: {capabilities.namespace_error or capabilities.failure_code}")
    root = Path(tempfile.mkdtemp(prefix=".bettervramd-sandbox-", dir=Path.home()))
    package_marker = root / "plugin" / "forbidden.txt"
    result_marker = root / "workspace" / "result.json"
    source = f"""
import json
import os
import socket
import time

result = {{}}
try:
    socket.socket()
except OSError:
    result["network_denied"] = True
else:
    result["network_denied"] = False

try:
    child = os.fork()
except OSError:
    result["process_denied"] = True
else:
    if child == 0:
        os._exit(0)
    os.waitpid(child, 0)
    result["process_denied"] = False

try:
    with open({str(package_marker)!r}, "w", encoding="utf-8") as stream:
        stream.write("not allowed")
except OSError:
    result["package_write_denied"] = True
else:
    result["package_write_denied"] = False

with open({str(result_marker)!r}, "w", encoding="utf-8") as stream:
    json.dump(result, stream)
time.sleep(0.25)
"""
    try:
        launcher, policy, workspace, _package = _real_bubblewrap_launcher(root, source, capabilities)
        connection = launcher.launch("sample.plugin", policy)
        try:
            exit_code = connection.wait(timeout=10)
            assert exit_code == 0, f"plugin exited with {exit_code}; stderr: {connection.diagnostics}"
        finally:
            connection.close()

        result = json.loads((workspace / "result.json").read_text(encoding="utf-8"))
        assert result == {
            "network_denied": True,
            "process_denied": True,
            "package_write_denied": True,
        }
        assert not package_marker.exists()
    finally:
        shutil.rmtree(root, ignore_errors=True)


@pytest.mark.skipif(sys.platform != "linux", reason="Requires real Linux namespaces, Landlock, and seccomp")
def test_application_runtime_starts_plugin_with_virtualenv_interpreter(tmp_path):
    from vramd.plugins.runtime_service import PluginRuntimeService

    capabilities = probe_linux_sandbox()
    if not capabilities.ready_for_backend:
        pytest.skip(
            f"Real Bubblewrap sandbox prerequisites unavailable: "
            f"{capabilities.namespace_error or capabilities.failure_code}"
        )

    workspace_root = tmp_path / "plugin-workspaces"
    marker = workspace_root / "sample.plugin" / "interpreter-prefix.txt"
    source = (
        "import json, sys\n"
        f"marker = {str(marker)!r}\n"
        "def respond(request, result):\n"
        "    print(json.dumps({'jsonrpc': '2.0', 'id': request['id'], 'result': result}), flush=True)\n"
        "for line in sys.stdin:\n"
        "    request = json.loads(line)\n"
        "    method = request.get('method')\n"
        "    if method == 'initialize':\n"
        "        with open(marker, 'w', encoding='utf-8') as stream:\n"
        "            stream.write(sys.prefix)\n"
        "        respond(request, {'protocolVersion': '1'})\n"
        "    elif method == 'shutdown':\n"
        "        respond(request, {})\n"
        "        break\n"
    )
    root, registry, _installed = _install_runtime_plugin(tmp_path, source=source)
    application_package = Path(__file__).resolve().parents[1] / "vramd"
    service = PluginRuntimeService.from_application(
        enabled=True,
        registry=registry,
        plugin_root=root,
        python_executable=sys.executable,
        application_package=application_package,
        runtime_roots=tuple(dict.fromkeys((Path(sys.prefix), Path(sys.base_prefix)))),
        data_root=tmp_path / "plugin-data",
        workspace_root=workspace_root,
    )

    try:
        assert service.availability.available is True, service.availability.reason
        started = service.start("sample.plugin")
        assert started["state"] == "running"
        assert marker.read_text(encoding="utf-8") == sys.prefix
        stopped = service.stop("sample.plugin")
        assert stopped["state"] == "stopped"
    finally:
        service.close()


def _host_descendants(root_pid: int) -> set[int]:
    found: set[int] = set()
    pending = [root_pid]
    while pending:
        parent = pending.pop()
        children_path = Path(f"/proc/{parent}/task/{parent}/children")
        try:
            children = [int(value) for value in children_path.read_text(encoding="ascii").split()]
        except (OSError, ValueError):
            continue
        for child in children:
            if child not in found:
                found.add(child)
                pending.append(child)
    return found


def _host_process_state(pid: int) -> str | None:
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="ascii")
    except OSError:
        return None
    return raw.rsplit(")", 1)[1].strip().split()[0]


@pytest.mark.skipif(sys.platform != "linux", reason="Requires real Linux namespaces, Landlock, and seccomp")
def test_real_bubblewrap_kill_reaps_plugin_process_tree():
    capabilities = probe_linux_sandbox()
    if not capabilities.ready_for_backend:
        pytest.skip(f"Real Bubblewrap sandbox prerequisites unavailable: {capabilities.namespace_error or capabilities.failure_code}")
    root = Path(tempfile.mkdtemp(prefix=".bettervramd-sandbox-", dir=Path.home()))
    ready_marker = root / "workspace" / "worker-ready"
    worker_source = (
        "import os,signal,time; "
        "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        f"open({str(ready_marker)!r}, 'w').write('ready'); "
        "time.sleep(60)"
    )
    source = f"""
import subprocess
import sys
import time

subprocess.Popen([sys.executable, "-c", {worker_source!r}], close_fds=True)
time.sleep(60)
"""
    connection = None
    worker_pid = None
    try:
        launcher, policy, _workspace, _package = _real_bubblewrap_launcher(
            root, source, capabilities, process_execution=True
        )
        connection = launcher.launch("sample.plugin", policy)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if ready_marker.exists():
                descendants = _host_descendants(connection.pid)
                leaves = [
                    pid for pid in descendants
                    if not (set(_host_descendants(pid)) & descendants)
                ]
                if leaves:
                    worker_pid = leaves[-1]
                    break
            time.sleep(0.02)
        assert worker_pid is not None, (
            "plugin worker process did not become visible; "
            f"process state={connection.poll() if connection is not None else None}; "
            f"stderr={connection.diagnostics if connection is not None else ''}"
        )
        connection.kill()
        assert connection.wait(timeout=5) != 0
        assert worker_pid is not None
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            state = _host_process_state(worker_pid)
            if state is None or state in {"Z", "X"}:
                break
            time.sleep(0.02)
        assert _host_process_state(worker_pid) in {None, "Z", "X"}
    finally:
        if connection is not None:
            if connection.poll() is None:
                connection.kill()
                try:
                    connection.wait(timeout=5)
                except Exception:
                    pass
            connection.close()
        shutil.rmtree(root, ignore_errors=True)
