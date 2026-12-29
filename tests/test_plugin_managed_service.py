from __future__ import annotations

from urllib.error import URLError

import pytest

from vramd.plugins.integration_launch import IntegrationLaunchSpec
from vramd.plugins.managed_service import (
    ManagedServiceHost,
    ManagedServiceStartupError,
    ManagedServiceState,
)
from vramd.plugins.sandbox_policy import SandboxPolicy


def launch_spec(port):
    return IntegrationLaunchSpec(
        executable="/usr/bin/python3",
        argv=("/package/service.py", "--port", str(port)),
        cwd="/package",
        package_root="/package",
        dependency_root="/package/.bvrplugin-runtime/dependencies",
    )


class FakeProcess:
    def __init__(self, *, exit_code=None):
        self.pid = 1234
        self.exit_code = exit_code
        self.terminated = False
        self.closed = False

    def poll(self):
        return self.exit_code

    def diagnostics(self):
        return "service diagnostic"

    def terminate(self, *, timeout=2.0):
        self.terminated = True
        self.exit_code = -15
        return self.exit_code

    def close(self):
        assert self.exit_code is not None
        self.closed = True


class FakeLauncher:
    def __init__(self, process):
        self.process = process
        self.spec = None
        self.policy = None
        self.integration_launch_called = False

    def launch_service(self, spec, policy):
        self.spec = spec
        self.policy = policy
        return self.process

    def launch(self, spec, policy):
        self.integration_launch_called = True
        raise AssertionError("Managed Services must not use the Integration launch path")


class ReadyResponse:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def test_managed_service_publishes_dynamic_loopback_endpoint_only_after_readiness():
    process = FakeProcess()
    launcher = FakeLauncher(process)
    observed = []

    def open_ready(url, *, timeout):
        observed.append((url, timeout))
        return ReadyResponse()

    host = ManagedServiceHost(
        launcher=launcher,
        launch_spec_factory=launch_spec,
        policy=SandboxPolicy(network_access=True),
        readiness_path="/",
        port_allocator=lambda: 43127,
        http_open=open_ready,
    )

    endpoint = host.start()

    assert endpoint == "http://127.0.0.1:43127"
    assert host.endpoint == endpoint
    assert host.state == ManagedServiceState.RUNNING
    assert launcher.spec.argv[-1] == "43127"
    assert launcher.policy.network_access is True
    assert launcher.integration_launch_called is False
    assert observed == [("http://127.0.0.1:43127/", 1.0)]

    host.stop()
    assert process.terminated is True
    assert process.closed is True
    assert host.state == ManagedServiceState.STOPPED
    assert host.endpoint is None


def test_managed_service_does_not_publish_endpoint_when_process_exits_early():
    process = FakeProcess(exit_code=7)
    launcher = FakeLauncher(process)
    host = ManagedServiceHost(
        launcher=launcher,
        launch_spec_factory=launch_spec,
        policy=SandboxPolicy(),
        port_allocator=lambda: 43128,
        http_open=lambda *_args, **_kwargs: ReadyResponse(),
    )

    with pytest.raises(ManagedServiceStartupError, match="exited before becoming ready"):
        host.start()

    assert host.endpoint is None
    assert host.state == ManagedServiceState.FAILED
    assert process.closed is True


def test_managed_service_stops_and_reaps_when_readiness_deadline_expires():
    process = FakeProcess()
    launcher = FakeLauncher(process)

    def unavailable(*_args, **_kwargs):
        raise URLError("not ready")

    host = ManagedServiceHost(
        launcher=launcher,
        launch_spec_factory=launch_spec,
        policy=SandboxPolicy(),
        startup_timeout=0.01,
        poll_interval=0.001,
        port_allocator=lambda: 43129,
        http_open=unavailable,
    )

    with pytest.raises(ManagedServiceStartupError, match="startup deadline"):
        host.start()

    assert process.terminated is True
    assert process.closed is True
    assert host.endpoint is None
    assert host.state == ManagedServiceState.FAILED


def test_managed_service_refresh_reports_unexpected_process_exit():
    process = FakeProcess()
    host = ManagedServiceHost(
        launcher=FakeLauncher(process),
        launch_spec_factory=launch_spec,
        policy=SandboxPolicy(),
        port_allocator=lambda: 43130,
        http_open=lambda *_args, **_kwargs: ReadyResponse(),
    )
    host.start()

    process.exit_code = 9

    assert host.refresh() == ManagedServiceState.FAILED
    assert host.endpoint is None
    assert "code 9" in host.failure
    assert process.closed is True


def test_managed_service_rejects_invalid_launch_spec_before_starting_process():
    process = FakeProcess()
    host = ManagedServiceHost(
        launcher=FakeLauncher(process),
        launch_spec_factory=lambda _port: object(),
        policy=SandboxPolicy(),
        port_allocator=lambda: 43131,
        http_open=lambda *_args, **_kwargs: ReadyResponse(),
    )

    with pytest.raises(ManagedServiceStartupError, match="launch specification"):
        host.start()

    assert process.closed is False
