from __future__ import annotations

import base64
import csv
import hashlib
import io
from pathlib import Path
from types import SimpleNamespace
import json
import platform
import sys
import zipfile

import pytest

from vramd.plugins.integration_config import ResolvedIntegrationCredentials
from vramd.plugins.components import ComponentRef
from vramd.plugins.integrations import IntegrationInstanceRef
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
from vramd.plugins.python_artifact_cache import CachedPythonWheel
from vramd.plugins.python_lockfile import validate_python_lockfile
from vramd.plugins.python_provider_environment import PythonProviderEnvironmentManager
from vramd.plugins.python_provider_wheel_installation import install_provider_wheel_set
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
    assert "runpy.run_path(" in bootstrap[5]
    assert "__bettervramd_credentials__" in bootstrap[5]
    assert "announce_unix_credential_channel" in bootstrap[5]
    assert bootstrap[5].index("announce_unix_credential_channel(credential_endpoint") < bootstrap[5].index("apply_seccomp_policy(")
    assert "sys.path[:] = [dependency_root, entrypoint_root, package_root, *base_sys_path]" in bootstrap[5]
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
    assert bootstrap[12:15] == (str(provider_root), str(purelib), str(platlib))
    payload = json.loads(bootstrap[7])
    provider_grants = [
        item for item in payload["filesystem"] if item["path"] == str(provider_root)
    ]
    assert provider_grants == [{"path": str(provider_root), "access": "read_only"}]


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
        dependency_root=None,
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
    script.write_text(
        "import sample_dep\n"
        "assert __bettervramd_credentials__['api_token'] == b'launch-smoke-secret'\n"
        "print(sample_dep.VALUE)\n",
        encoding="utf-8",
    )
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
    credentials = ResolvedIntegrationCredentials(
        {"api_token": bytearray(b"launch-smoke-secret")},
        instance_ref=IntegrationInstanceRef(
            ComponentRef("sample.integration", "server"), "primary"
        ),
    )
    child = launcher.launch(spec, SandboxPolicy(), credentials=credentials)
    try:
        assert child.stdout.readline() == b"private-dependency\n"
        assert child.wait() == 0
    finally:
        if child.poll() is None:
            child.terminate()
        child.close()



def _provider_smoke_wheel() -> bytes:
    distribution = "provider_probe"
    version = "1.0.0"
    dist_info = f"{distribution}-{version}.dist-info"
    payloads = {
        "provider_probe/__init__.py": b"VALUE = 'published-provider-wheel'\n",
        f"{dist_info}/METADATA": (
            "Metadata-Version: 2.1\nName: provider-probe\nVersion: 1.0.0\n\n"
        ).encode(),
        f"{dist_info}/WHEEL": (
            "Wheel-Version: 1.0\nGenerator: smoke-test\n"
            "Root-Is-Purelib: true\nTag: py3-none-any\n\n"
        ).encode(),
    }
    record = io.StringIO(newline="")
    writer = csv.writer(record, lineterminator="\n")
    for name, payload in sorted(payloads.items()):
        digest = base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).decode().rstrip("=")
        writer.writerow((name, f"sha256={digest}", str(len(payload))))
    writer.writerow((f"{dist_info}/RECORD", "", ""))
    payloads[f"{dist_info}/RECORD"] = record.getvalue().encode()
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, payload in payloads.items():
            archive.writestr(name, payload)
    return output.getvalue()


class _ProviderSmokeWheelCache:
    def __init__(self, root: Path, payload: bytes) -> None:
        self.root = root
        self.payload = payload

    def get_or_acquire(self, artifact):
        path = self.root / artifact.filename
        path.write_bytes(self.payload)
        return CachedPythonWheel(artifact, path, len(self.payload), artifact.sha256)


@pytest.mark.skipif(
    sys.platform != "linux"
    or sys.implementation.name != "cpython"
    or sys.version_info[:2] != (3, 14)
    or platform.machine() not in {"x86_64", "AMD64"},
    reason="provider-backed Bubblewrap smoke requires Linux CPython 3.14",
)
def test_provider_backed_integration_real_bubblewrap_smoke(tmp_path: Path):
    capabilities = probe_linux_sandbox()
    if not capabilities.ready_for_backend:
        pytest.skip("Existing Linux sandbox prerequisite probe is not ready.")

    wheel = _provider_smoke_wheel()
    filename = "provider_probe-1.0.0-py3-none-any.whl"
    lockfile = validate_python_lockfile({
        "lock_version": 1,
        "source": "https://pypi.org",
        "artifacts": [{
            "kind": "python-wheel",
            "name": "provider_probe",
            "version": "1.0.0",
            "filename": filename,
            "sha256": hashlib.sha256(wheel).hexdigest(),
            "requires_python": None,
            "tags": ["py3-none-any"],
        }],
    })

    manager = PythonProviderEnvironmentManager(
        tmp_path / "provider-environments",
        interpreter=sys.executable,
    )
    staged = manager.stage(
        provider_installation_id="provider_smoke_001",
        operation_id="operation_smoke_001",
        location_id="smoke/provider",
        lockfile=lockfile,
    )
    published = None
    try:
        cache_root = tmp_path / "wheel-cache"
        cache_root.mkdir()
        install_provider_wheel_set(
            staged,
            _ProviderSmokeWheelCache(cache_root, wheel),
        )
        published = manager.publish(staged, provider_version="1.0.0")
        provider_record = {
            "installation_id": "provider_smoke_001",
            "provider_id": "com.example.python",
            "provider_version": "1.0.0",
            "kind": "python-runtime",
            "scope": "provider-isolated",
            "provisioning": {
                "strategy": "python-wheel-set",
                "lockfile": "runtime.lock.json",
            },
            "verification_status": "verified",
            "lifecycle_state": "installed",
            "location_id": "smoke/provider",
        }
        resolved = manager.resolve_published(provider_record)

        package = tmp_path / "integration-package"
        package.mkdir()
        script = package / "server.py"
        poison_pythonpath = tmp_path / "pythonpath-poison"
        poison_user_site = tmp_path / "user-site-poison"
        other_provider = tmp_path / "other-provider"
        app_venv_site = Path(sys.prefix) / "lib" / "python3.14" / "site-packages"
        base_venv_site = Path(sys.base_prefix) / "lib" / "python3.14" / "site-packages"
        for root in (poison_pythonpath, poison_user_site, other_provider):
            (root / "provider_probe").mkdir(parents=True)
            (root / "provider_probe" / "__init__.py").write_text(
                "VALUE = 'wrong-provider'\n", encoding="utf-8"
            )

        script.write_text(
            "import json, pathlib, sys\n"
            "import provider_probe\n"
            f"provider_root = pathlib.Path({str(resolved.path)!r}).resolve()\n"
            f"provider_purelib = pathlib.Path({str(resolved.purelib)!r}).resolve()\n"
            f"forbidden = [pathlib.Path({str(poison_pythonpath)!r}), "
            f"pathlib.Path({str(poison_user_site)!r}), "
            f"pathlib.Path({str(other_provider)!r}), "
            f"pathlib.Path({str(app_venv_site)!r}), "
            f"pathlib.Path({str(base_venv_site)!r})]\n"
            "assert pathlib.Path(provider_probe.__file__).resolve().is_relative_to(provider_purelib)\n"
            "assert provider_probe.VALUE == 'published-provider-wheel'\n"
            "for entry in sys.path:\n"
            "    resolved_entry = pathlib.Path(entry or '.').resolve()\n"
            "    assert not any(resolved_entry == root or resolved_entry.is_relative_to(root) "
            "for root in forbidden), (entry, forbidden)\n"
            "try:\n"
            "    (provider_root / 'write-probe').write_text('not allowed')\n"
            "except OSError:\n"
            "    write_denied = True\n"
            "else:\n"
            "    write_denied = False\n"
            "sys.stderr.write('provider-smoke-diagnostic\\n'); sys.stderr.flush()\n"
            "request = sys.stdin.readline().rstrip('\\n')\n"
            "print(json.dumps({'request': request, 'module_value': provider_probe.VALUE, "
            "'module_path': str(pathlib.Path(provider_probe.__file__).resolve()), "
            "'write_denied': write_denied}), flush=True)\n"
            "if not write_denied: raise SystemExit(41)\n",
            encoding="utf-8",
        )
        spec = resolve_provider_backed_integration_launch_spec(
            provider_environment=resolved,
            package_root=package,
            runtime={"kind": "python", "entrypoint": "server.py"},
            arguments=("--transport=stdio",),
        )
        application_package = Path(__file__).resolve().parents[1] / "vramd"
        runtime_roots = tuple(dict.fromkeys((
            Path(sys.prefix).resolve(),
            Path(sys.base_prefix).resolve(),
        )))
        launcher = LinuxBubblewrapIntegrationLauncher(
            application_package=application_package,
            runtime_roots=runtime_roots,
            capabilities=capabilities,
        )
        policy = SandboxPolicy(
            environment_variables=("PYTHONPATH", "PYTHONUSERBASE"),
        )
        credentials = ResolvedIntegrationCredentials(
            {},
            instance_ref=IntegrationInstanceRef(
                ComponentRef("provider.smoke", "server"), "primary"
            ),
        )
        child = launcher.launch(
            spec,
            policy,
            environment={
                "PYTHONPATH": str(poison_pythonpath),
                "PYTHONUSERBASE": str(poison_user_site),
            },
            credentials=credentials,
        )
        try:
            child.stdin.write(b"provider-smoke-request\n")
            child.stdin.flush()
            response = json.loads(child.stdout.readline().decode("utf-8"))
            assert response["request"] == "provider-smoke-request"
            assert response["module_value"] == "published-provider-wheel"
            assert Path(response["module_path"]).is_relative_to(resolved.purelib)
            assert response["write_denied"] is True
            assert child.wait() == 0
            assert child.diagnostics() == "provider-smoke-diagnostic"
            assert not (resolved.path / "write-probe").exists()
        finally:
            if child.poll() is None:
                child.terminate()
            child.close()
    finally:
        if published is not None:
            manager.rollback_published(published)
        else:
            manager.rollback_staged(staged)
