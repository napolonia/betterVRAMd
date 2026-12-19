from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import json
import sys

import pytest

from vramd.plugins.integration_launch import (
    IntegrationLaunchError,
    IntegrationLaunchSpec,
    resolve_integration_launch_spec,
    resolve_provider_backed_integration_launch_spec,
)
from vramd.plugins.linux_integration_launcher import (
    LinuxBubblewrapIntegrationLauncher,
    LinuxIntegrationLaunchError,
)
from vramd.plugins.linux_sandbox import LinuxSandboxCapabilities, probe_linux_sandbox
from vramd.plugins.sandbox_policy import (
    FilesystemAccess,
    FilesystemGrant,
    SandboxPolicy,
)


def _fixture(tmp_path: Path, *, network_access: bool = True):
    application = tmp_path / "application" / "vramd"
    runtime = tmp_path / "runtime"
    package = tmp_path / "installed" / "sample.integration"
    dependencies = package / ".bvrplugin-runtime" / "dependencies"
    script = package / "src" / "server.py"
    data = tmp_path / "integration-data"
    for path in (application, runtime / "bin", script.parent, dependencies, data):
        path.mkdir(parents=True)
    interpreter = runtime / "bin" / "python"
    interpreter.write_text("# trusted interpreter placeholder\n", encoding="utf-8")
    interpreter.chmod(0o700)
    script.write_text("# generated console script placeholder\n", encoding="utf-8")
    policy = SandboxPolicy(
        filesystem=(FilesystemGrant(str(data), FilesystemAccess.READ_WRITE),),
        network_access=network_access,
    )
    spec = IntegrationLaunchSpec(
        executable=str(interpreter),
        argv=(
            str(script),
            "--instance-url",
            "http://127.0.0.1:8080",
            "--transport=stdio",
        ),
        cwd=str(package),
        package_root=str(package),
        dependency_root=str(dependencies),
    )
    capabilities = LinuxSandboxCapabilities(
        platform="linux",
        bubblewrap_path="/usr/bin/bwrap",
        bubblewrap_version="bubblewrap 0.11.1",
        namespace_probe_passed=True,
        landlock_abi=7,
        seccomp_library="libseccomp.so.2",
        cgroup2_controllers=(),
    )
    launcher = LinuxBubblewrapIntegrationLauncher(
        application_package=application,
        runtime_roots=(runtime,),
        capabilities=capabilities,
    )
    return application, runtime, data, spec, policy, launcher


def _searxng_runtime_fixture(tmp_path: Path):
    package = tmp_path / "installed" / "web-search"
    entrypoint = package / "searxng" / "__main__.py"
    dependencies = package / ".bvrplugin-runtime" / "dependencies"
    entrypoint.parent.mkdir(parents=True)
    dependencies.mkdir(parents=True)
    entrypoint.write_text("from searxng import main\nmain()\n", encoding="utf-8")
    (package / "searxng" / "__init__.py").write_text("def main(): pass\n", encoding="utf-8")
    return package, entrypoint, dependencies


def test_resolve_package_owned_searxng_entrypoint_and_stdio_arguments(tmp_path: Path):
    package, entrypoint, dependencies = _searxng_runtime_fixture(tmp_path)

    spec = resolve_integration_launch_spec(
        executable="/opt/bettervramd/.venv/bin/python",
        package_root=package,
        runtime={"kind": "python", "entrypoint": "searxng/__main__.py", "wheels": []},
        arguments=(
            "--instance-url=http://127.0.0.1:8080",
            "--transport=stdio",
            "--timeout=30",
            "--log-level=WARNING",
        ),
    )

    assert spec.argv == (
        str(entrypoint),
        "--instance-url=http://127.0.0.1:8080",
        "--transport=stdio",
        "--timeout=30",
        "--log-level=WARNING",
    )
    assert spec.package_root == str(package)
    assert spec.dependency_root == str(dependencies)
    assert spec.cwd == str(package)


@pytest.mark.parametrize("entrypoint", ("../outside.py", "/absolute.py", "searxng/../outside.py", "searxng/server.txt"))
def test_resolve_integration_launch_spec_rejects_unsafe_entrypoint(tmp_path: Path, entrypoint: str):
    package, _script, _dependencies = _searxng_runtime_fixture(tmp_path)

    with pytest.raises(IntegrationLaunchError, match="safe package-relative"):
        resolve_integration_launch_spec(
            executable="/opt/python",
            package_root=package,
            runtime={"kind": "python", "entrypoint": entrypoint},
        )


def test_resolve_integration_launch_spec_rejects_symlinked_entrypoint(tmp_path: Path):
    package, entrypoint, _dependencies = _searxng_runtime_fixture(tmp_path)
    outside = tmp_path / "outside.py"
    outside.write_text("pass\n", encoding="utf-8")
    entrypoint.unlink()
    entrypoint.symlink_to(outside)

    with pytest.raises(IntegrationLaunchError, match="cannot contain symlinks"):
        resolve_integration_launch_spec(
            executable="/opt/python",
            package_root=package,
            runtime={"kind": "python", "entrypoint": "searxng/__main__.py"},
        )


def test_integration_launch_spec_requires_absolute_trusted_paths(tmp_path):
    package = tmp_path / "package"
    dependencies = package / ".bvrplugin-runtime" / "dependencies"
    with pytest.raises(IntegrationLaunchError, match="absolute"):
        IntegrationLaunchSpec("python", ("/opt/tool/server",), "/opt", str(package), str(dependencies))
    with pytest.raises(IntegrationLaunchError, match="absolute"):
        IntegrationLaunchSpec("/opt/python", ("server",), "/opt", str(package), str(dependencies))
    with pytest.raises(IntegrationLaunchError, match="NUL-free"):
        IntegrationLaunchSpec("/opt/python", ("/opt/server", "bad" + chr(0)), "/opt", str(package), str(dependencies))


def test_integration_bubblewrap_command_uses_shared_sandbox_base(tmp_path):
    application, runtime, data, spec, policy, launcher = _fixture(tmp_path)

    command = launcher.build_command(spec, policy)

    assert command[0] == "/usr/bin/bwrap"
    assert "--die-with-parent" in command
    assert "--unshare-user" in command
    assert "--unshare-pid" in command
    assert "--unshare-net" not in command
    assert "--json-status-fd" not in command
    assert ("--ro-bind", str(runtime), str(runtime)) in tuple(
        tuple(command[index:index + 3])
        for index, value in enumerate(command[:-2])
        if value == "--ro-bind"
    )
    assert ("--ro-bind", str(application), str(application)) in tuple(
        tuple(command[index:index + 3])
        for index, value in enumerate(command[:-2])
        if value == "--ro-bind"
    )
    assert ("--ro-bind", str(spec.package_root), str(spec.package_root)) in tuple(
        tuple(command[index:index + 3])
        for index, value in enumerate(command[:-2])
        if value == "--ro-bind"
    )
    assert ("--bind", str(data), str(data)) in tuple(
        tuple(command[index:index + 3])
        for index, value in enumerate(command[:-2])
        if value == "--bind"
    )
    separator = command.index("--")
    bootstrap = command[separator + 1:]
    assert bootstrap[:5] == (spec.executable, "-I", "-S", "-B", "-c")
    assert "apply_landlock_policy(policy)" in bootstrap[5]
    assert "apply_seccomp_policy(" in bootstrap[5]
    assert "runpy.run_path(argv[0], run_name=\"__main__\")" in bootstrap[5]
    assert "sys.path[:] = [dependency_root, entrypoint_root, package_root, *base_sys_path]" in bootstrap[5]
    assert "announce_unix_credential_channel" not in bootstrap[5]
    compile(bootstrap[5], "<integration-bootstrap>", "exec")
    assert str(spec.argv[0]) in bootstrap[8]
    assert "--instance-url" in bootstrap[8]
    assert "http://127.0.0.1:8080" in bootstrap[8]
    assert "--transport=stdio" in bootstrap[8]
    assert bootstrap[9] == spec.cwd
    assert bootstrap[10] == spec.package_root
    assert bootstrap[11] == spec.dependency_root



def test_provider_backed_integration_uses_only_provider_libraries_and_read_only_mount(tmp_path):
    application, runtime, data, _legacy_spec, policy, launcher = _fixture(tmp_path)
    Path(_legacy_spec.dependency_root).rmdir()
    Path(_legacy_spec.dependency_root).parent.rmdir()
    provider_root = tmp_path / "provider-environments" / "provider-a"
    provider_bin = provider_root / "bin"
    purelib = provider_root / "lib" / "python3.14" / "site-packages"
    platlib = provider_root / "lib64" / "python3.14" / "site-packages"
    provider_bin.mkdir(parents=True)
    purelib.mkdir(parents=True)
    platlib.mkdir(parents=True)
    provider_python = provider_bin / "python"
    provider_python.symlink_to(runtime / "bin" / "python")
    provider = SimpleNamespace(
        path=provider_root,
        python_executable=provider_python,
        purelib=purelib,
        platlib=platlib,
    )

    spec = resolve_provider_backed_integration_launch_spec(
        provider_environment=provider,
        package_root=tmp_path / "installed" / "sample.integration",
        runtime={"kind": "python", "entrypoint": "src/server.py"},
        arguments=("--transport=stdio",),
    )
    command = launcher.build_command(spec, policy)

    ro_binds = tuple(
        tuple(command[index:index + 3])
        for index, value in enumerate(command[:-2])
        if value == "--ro-bind"
    )
    assert ("--ro-bind", str(provider_root), str(provider_root)) in ro_binds
    assert ("--ro-bind", str(runtime), str(runtime)) in ro_binds
    separator = command.index("--")
    bootstrap = command[separator + 1:]
    assert bootstrap[:5] == (str(provider_python), "-I", "-S", "-B", "-c")
    assert "sys.path[:] = [provider_purelib, provider_platlib, entrypoint_root, package_root, *base_sys_path]" in bootstrap[5]
    assert "provider_real_root" in bootstrap[5]
    assert "provider_real_root + os.sep" in bootstrap[5]
    assert "dependency_root, entrypoint_root" in bootstrap[5]
    assert bootstrap[12:] == (str(provider_root), str(purelib), str(platlib))
    payload = json.loads(bootstrap[7])
    provider_grants = [
        item for item in payload["filesystem"] if item["path"] == str(provider_root)
    ]
    assert provider_grants == [{"path": str(provider_root), "access": "read-only"}]


def test_provider_backed_integration_rejects_non_symlink_interpreter(tmp_path):
    application, runtime, _data, spec, policy, launcher = _fixture(tmp_path)
    provider_root = tmp_path / "provider-environments" / "provider-a"
    provider_bin = provider_root / "bin"
    purelib = provider_root / "lib" / "python3.14" / "site-packages"
    platlib = provider_root / "lib64" / "python3.14" / "site-packages"
    provider_bin.mkdir(parents=True)
    purelib.mkdir(parents=True)
    platlib.mkdir(parents=True)
    provider_python = provider_bin / "python"
    provider_python.write_text("# untrusted interpreter replacement\\n", encoding="utf-8")
    provider_python.chmod(0o700)
    provider_spec = IntegrationLaunchSpec(
        executable=str(provider_python),
        argv=spec.argv,
        cwd=spec.cwd,
        package_root=spec.package_root,
        dependency_root=spec.dependency_root,
        provider_environment_root=str(provider_root),
        provider_purelib=str(purelib),
        provider_platlib=str(platlib),
    )
    with pytest.raises(LinuxIntegrationLaunchError, match="manager-validated venv symlink"):
        launcher.build_command(provider_spec, policy)


def test_integration_network_denial_is_enforced_by_existing_namespace_policy(tmp_path):
    _application, _runtime, _data, spec, policy, launcher = _fixture(
        tmp_path, network_access=False
    )
    command = launcher.build_command(spec, policy)
    assert "--unshare-net" in command


def test_integration_launcher_rejects_process_execution_grant(tmp_path):
    _application, _runtime, _data, spec, policy, launcher = _fixture(tmp_path)
    permissive = SandboxPolicy(
        filesystem=policy.filesystem,
        network_access=policy.network_access,
        process_execution=True,
    )
    with pytest.raises(LinuxIntegrationLaunchError, match="process execution"):
        launcher.build_command(spec, permissive)


def test_integration_launcher_rejects_runtime_or_script_outside_approved_mounts(tmp_path):
    _application, _runtime, _data, spec, policy, launcher = _fixture(tmp_path)
    outside = tmp_path / "outside-script"
    outside.write_text("pass\n", encoding="utf-8")
    bad_spec = IntegrationLaunchSpec(
        executable=spec.executable,
        argv=(str(outside),),
        cwd=spec.cwd,
        package_root=spec.package_root,
        dependency_root=spec.dependency_root,
    )
    with pytest.raises(LinuxIntegrationLaunchError, match="inside its installed package"):
        launcher.build_command(bad_spec, policy)


def test_integration_launcher_rejects_dependency_root_outside_package(tmp_path):
    _application, _runtime, _data, spec, policy, launcher = _fixture(tmp_path)
    outside = tmp_path / "outside-dependencies"
    outside.mkdir()
    bad_spec = IntegrationLaunchSpec(
        executable=spec.executable,
        argv=spec.argv,
        cwd=spec.cwd,
        package_root=spec.package_root,
        dependency_root=str(outside),
    )

    with pytest.raises(LinuxIntegrationLaunchError, match="inside their installed package"):
        launcher.build_command(bad_spec, policy)


def test_integration_launcher_rejects_missing_sandbox_prerequisites(tmp_path):
    application, runtime, _data, _spec, _policy, _launcher = _fixture(tmp_path)
    unavailable = LinuxSandboxCapabilities(
        platform="linux",
        bubblewrap_path="/usr/bin/bwrap",
        bubblewrap_version="bubblewrap 0.11.1",
        namespace_probe_passed=False,
        landlock_abi=7,
        seccomp_library="libseccomp.so.2",
        cgroup2_controllers=(),
        failure_code="required_namespaces_unavailable",
    )
    with pytest.raises(LinuxIntegrationLaunchError, match="prerequisites are unavailable"):
        LinuxBubblewrapIntegrationLauncher(
            application_package=application,
            runtime_roots=(runtime,),
            capabilities=unavailable,
        )



def test_integration_launcher_real_bubblewrap_smoke(tmp_path):
    if sys.platform != "linux":
        pytest.skip("The real Integration sandbox smoke test requires Linux.")
    capabilities = probe_linux_sandbox()
    if not capabilities.ready_for_backend:
        pytest.skip("Existing Linux sandbox prerequisite probe is not ready.")

    runtime = Path(sys.prefix).resolve()
    package = tmp_path / "integration-package"
    dependencies = package / ".bvrplugin-runtime" / "dependencies"
    dependencies.mkdir(parents=True)
    script = package / "smoke.py"
    (dependencies / "sample_dep").mkdir()
    (dependencies / "sample_dep" / "__init__.py").write_text(
        "VALUE = 'private-dependency'\n", encoding="utf-8"
    )
    script.write_text("import sample_dep\nprint(sample_dep.VALUE)\n", encoding="utf-8")
    application_package = Path(__file__).resolve().parents[1] / "vramd"
    runtime_roots = tuple(dict.fromkeys((
        Path(sys.prefix).resolve(),
        Path(sys.base_prefix).resolve(),
    )))
    spec = IntegrationLaunchSpec(
        executable=str(Path(sys.executable).absolute()),
        argv=(str(script),),
        cwd=str(package.resolve()),
        package_root=str(package.resolve()),
        dependency_root=str(dependencies.resolve()),
    )
    launcher = LinuxBubblewrapIntegrationLauncher(
        application_package=application_package,
        runtime_roots=runtime_roots,
        capabilities=capabilities,
    )
    child = launcher.launch(spec, SandboxPolicy())
    try:
        assert child.stdout.readline() == b"private-dependency\n"
        assert child.wait() == 0
    finally:
        if child.poll() is None:
            child.terminate()
        child.close()
