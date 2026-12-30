from __future__ import annotations

import io

import pytest

from vramd.plugins.integration_launch import IntegrationLaunchSpec
from vramd.plugins.integration_process import IntegrationProcess
from vramd.plugins.managed_integration_process import (
    ManagedIntegrationProcessError,
    ManagedIntegrationProcessHost,
    ManagedIntegrationProcessState,
)
from vramd.plugins.sandbox_policy import SandboxPolicy


class FakeThread:
    def __init__(self):
        self.joined = False

    def join(self):
        self.joined = True


class FakeProcess:
    def __init__(self, *, returncode=None, diagnostics=b""):
        self.pid = 1234
        self.returncode = returncode
        self.stdin = io.BytesIO()
        self.stdout = io.BytesIO()
        self.stderr = io.BytesIO(diagnostics)
        self.guard = FakeThread()
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = 0

    def kill(self):
        self.killed = True
        self.returncode = -9


class FakeLauncher:
    def __init__(self, process):
        self.process = process
        self.calls = []

    def launch(self, spec, policy, *, environment=None):
        self.calls.append((spec, policy, dict(environment or {})))
        return self.process


def _spec(tmp_path):
    package = tmp_path / "package"
    package.mkdir()
    entrypoint = package / "integration.py"
    entrypoint.write_text("pass\n", encoding="utf-8")
    dependencies = package / ".bvrplugin-runtime" / "dependencies"
    dependencies.mkdir(parents=True)
    return IntegrationLaunchSpec(
        executable="/usr/bin/python3",
        argv=(str(entrypoint),),
        cwd=str(package),
        package_root=str(package),
        dependency_root=str(dependencies),
    )


def _handle(fake):
    return IntegrationProcess(fake, fake.stderr, fake.guard)


def test_managed_integration_process_launches_with_service_environment_and_releases_on_stop(tmp_path):
    fake = FakeProcess()
    launcher = FakeLauncher(_handle(fake))
    released = []
    environment = {
        "BETTER_VRAMD_SERVICE_ENDPOINTS": '{"org.example.engine":"http://127.0.0.1:8123"}'
    }
    host = ManagedIntegrationProcessHost(
        launcher=launcher,
        launch_spec=_spec(tmp_path),
        policy=SandboxPolicy(
            network_access=True,
            environment_variables=("BETTER_VRAMD_SERVICE_ENDPOINTS",),
        ),
        environment=environment,
        release_dependencies=lambda: released.append(True),
    )

    process = host.start()

    assert process.pid == 1234
    assert host.state == ManagedIntegrationProcessState.RUNNING
    assert launcher.calls[0][2] == environment
    assert released == []

    host.stop()

    assert fake.terminated is True
    assert fake.stdin.closed and fake.stdout.closed and fake.stderr.closed
    assert fake.guard.joined is True
    assert host.state == ManagedIntegrationProcessState.STOPPED
    assert released == [True]


def test_force_quit_kills_and_reaps_before_releasing_service_dependencies(tmp_path):
    fake = FakeProcess()
    released = []
    host = ManagedIntegrationProcessHost(
        launcher=FakeLauncher(_handle(fake)),
        launch_spec=_spec(tmp_path),
        policy=SandboxPolicy(),
        release_dependencies=lambda: released.append(True),
    )
    host.start()

    assert host.force_quit() == -9

    assert fake.killed is True
    assert fake.terminated is False
    assert fake.stdin.closed and fake.stdout.closed and fake.stderr.closed
    assert fake.guard.joined is True
    assert host.state == ManagedIntegrationProcessState.STOPPED
    assert released == [True]


def test_failed_force_quit_retains_service_dependency_until_process_exits(tmp_path):
    class FailingKillProcess(FakeProcess):
        def kill(self):
            raise RuntimeError("controlled kill failure")

    fake = FailingKillProcess()
    released = []
    host = ManagedIntegrationProcessHost(
        launcher=FakeLauncher(_handle(fake)),
        launch_spec=_spec(tmp_path),
        policy=SandboxPolicy(),
        release_dependencies=lambda: released.append(True),
    )
    host.start()

    with pytest.raises(ManagedIntegrationProcessError, match="force-quit and reaped"):
        host.force_quit()

    assert released == []
    assert fake.stdin.closed is False
    assert host.state == ManagedIntegrationProcessState.FAILED

    fake.returncode = 9
    assert host.state == ManagedIntegrationProcessState.FAILED
    assert fake.stdin.closed and fake.stdout.closed and fake.stderr.closed
    assert released == [True]


def test_managed_integration_process_releases_dependencies_after_unexpected_exit(tmp_path):
    fake = FakeProcess(diagnostics=b"wrapper failed")
    launcher = FakeLauncher(_handle(fake))
    released = []
    host = ManagedIntegrationProcessHost(
        launcher=launcher,
        launch_spec=_spec(tmp_path),
        policy=SandboxPolicy(),
        release_dependencies=lambda: released.append(True),
    )
    host.start()

    fake.returncode = 7

    assert host.state == ManagedIntegrationProcessState.FAILED
    assert "code 7" in (host.failure or "")
    assert "wrapper failed" in (host.failure or "")
    assert fake.stdin.closed and fake.stdout.closed and fake.stderr.closed
    assert fake.guard.joined is True
    assert released == [True]


def test_managed_integration_process_rejects_immediate_exit_and_releases_dependencies(tmp_path):
    fake = FakeProcess(returncode=3, diagnostics=b"startup error")
    launcher = FakeLauncher(_handle(fake))
    released = []
    host = ManagedIntegrationProcessHost(
        launcher=launcher,
        launch_spec=_spec(tmp_path),
        policy=SandboxPolicy(),
        release_dependencies=lambda: released.append(True),
    )

    with pytest.raises(ManagedIntegrationProcessError, match="exited during startup"):
        host.start()

    assert "startup error" in (host.failure or "")
    assert fake.stdin.closed and fake.stdout.closed and fake.stderr.closed
    assert fake.guard.joined is True
    assert released == [True]


def test_managed_integration_process_rejects_invalid_environment(tmp_path):
    fake = FakeProcess()
    with pytest.raises(ValueError, match="NUL-free"):
        ManagedIntegrationProcessHost(
            launcher=FakeLauncher(_handle(fake)),
            launch_spec=_spec(tmp_path),
            policy=SandboxPolicy(),
            environment={"BAD": "value\x00"},
        )


def test_failed_stop_retains_service_reference_until_integration_exits(tmp_path):
    class FailingTerminateProcess(FakeProcess):
        def terminate(self):
            raise RuntimeError("controlled terminate failure")

    fake = FailingTerminateProcess()
    released = []
    host = ManagedIntegrationProcessHost(
        launcher=FakeLauncher(_handle(fake)),
        launch_spec=_spec(tmp_path),
        policy=SandboxPolicy(),
        release_dependencies=lambda: released.append(True),
    )
    host.start()

    with pytest.raises(ManagedIntegrationProcessError, match="could not be stopped and reaped"):
        host.stop()

    assert released == []
    assert fake.stdin.closed is False

    fake.returncode = 9

    assert host.state == ManagedIntegrationProcessState.FAILED
    assert fake.stdin.closed and fake.stdout.closed and fake.stderr.closed
    assert released == [True]
