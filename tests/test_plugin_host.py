from __future__ import annotations

from collections import deque

import pytest

from vramd.plugins.sandbox_policy import SandboxPolicy
from vramd.plugins.host import (
    PluginProcessHost,
    PluginProcessState,
    PluginSandboxUnavailableError,
    PluginShutdownError,
    PluginStartupError,
)


class FakeChannel:
    plugin_id = "example.plugin"
    pid = 4242

    def __init__(self):
        self.close_calls = 0

    def close(self):
        self.close_calls += 1


class FakeConnection:
    def __init__(self, *, initialize_result=None, request_error=None, waits=(), credential_channel=None, diagnostics=""):
        self.initialize_result = initialize_result or {"protocolVersion": "1"}
        self.request_error = request_error
        self.waits = deque(waits)
        self.requests = []
        self.notifications = []
        self.active_request_id = 7
        self.terminate_calls = 0
        self.kill_calls = 0
        self.close_calls = 0
        self.exit_code = None
        self.credential_channel = credential_channel
        self.diagnostics = diagnostics

    @property
    def pid(self):
        return 4242

    def request(self, method, params, *, timeout):
        self.requests.append((method, params, timeout))
        if self.request_error:
            raise self.request_error
        if method == "initialize":
            return self.initialize_result
        if method == "shutdown":
            return {}
        return {}

    def notify(self, method, params=None):
        self.notifications.append((method, params))

    def poll(self):
        return self.exit_code

    def wait(self, *, timeout):
        result = self.waits.popleft() if self.waits else 0
        if isinstance(result, BaseException):
            raise result
        self.exit_code = result
        return result

    def terminate(self):
        self.terminate_calls += 1

    def kill(self):
        self.kill_calls += 1

    def close(self):
        self.close_calls += 1


class FakeLauncher:
    def __init__(self, connection=None):
        self.connection = connection or FakeConnection()
        self.launched = []

    def launch(self, plugin_id, policy):
        self.launched.append((plugin_id, policy))
        return self.connection


def test_start_requires_an_explicit_sandbox_launcher():
    host = PluginProcessHost("example.plugin", None)

    with pytest.raises(PluginSandboxUnavailableError, match="sandbox launcher"):
        host.start()

    assert host.state == PluginProcessState.FAILED
    assert host.pid is None


def test_start_negotiates_protocol_before_reporting_running():
    connection = FakeConnection()
    launcher = FakeLauncher(connection)
    host = PluginProcessHost("example.plugin", launcher)

    host.start()

    assert host.state == PluginProcessState.RUNNING
    assert host.pid == 4242
    assert launcher.launched == [("example.plugin", host.sandbox_policy)]
    assert connection.requests == [
        ("initialize", {
            "protocolVersion": "1",
            "pluginId": "example.plugin",
        }, 10.0)
    ]
    assert connection.notifications == [("initialized", {})]


def test_incompatible_protocol_fails_closed_and_cleans_up():
    connection = FakeConnection(initialize_result={"protocolVersion": "2"})
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))

    with pytest.raises(PluginStartupError, match="incompatible"):
        host.start()

    assert host.state == PluginProcessState.FAILED
    assert connection.terminate_calls == 1
    assert connection.close_calls == 1
    assert connection.notifications == []


def test_startup_error_terminates_child_and_preserves_failure():
    connection = FakeConnection(request_error=TimeoutError("handshake timeout"))
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))

    with pytest.raises(PluginStartupError, match="handshake timeout"):
        host.start()

    assert host.state == PluginProcessState.FAILED
    assert "handshake timeout" in host.failure
    assert connection.terminate_calls == 1
    assert connection.close_calls == 1


def test_child_exit_is_observed_without_automatic_restart():
    connection = FakeConnection()
    launcher = FakeLauncher(connection)
    host = PluginProcessHost("example.plugin", launcher)
    host.start()
    connection.exit_code = 7

    assert host.state == PluginProcessState.FAILED
    assert host.exit_code == 7
    assert launcher.launched == [("example.plugin", host.sandbox_policy)]
    assert connection.close_calls == 1


def test_clean_child_exit_is_reported_as_exited():
    connection = FakeConnection()
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))
    host.start()
    connection.exit_code = 0

    assert host.state == PluginProcessState.EXITED


def test_stop_uses_protocol_shutdown_before_closing():
    connection = FakeConnection(waits=[0])
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))
    host.start()

    host.stop()

    assert host.state == PluginProcessState.STOPPED
    assert [item[0] for item in connection.requests] == ["initialize", "shutdown"]
    assert connection.terminate_calls == 0
    assert connection.kill_calls == 0
    assert connection.close_calls == 1


def test_cancel_action_sends_correlated_json_rpc_notification():
    connection = FakeConnection()
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))
    host.start()
    host._active_operation_id = "a" * 32

    host.cancel_action("a" * 32)

    assert connection.notifications[-1] == ("$/cancelRequest", {"id": 7})


def test_cancel_action_rejects_stale_operation_identity():
    connection = FakeConnection()
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))
    host.start()
    host._active_operation_id = "a" * 32

    with pytest.raises(RuntimeError, match="no longer active"):
        host.cancel_action("b" * 32)

    assert connection.notifications == [("initialized", {})]


def test_force_quit_kills_and_reaps_without_protocol_shutdown():
    connection = FakeConnection(waits=[-9])
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))
    host.start()
    host._active_operation_id = 'a' * 32

    host.force_quit('a' * 32)

    assert connection.requests == [
        ("initialize", {"protocolVersion": "1", "pluginId": "example.plugin"}, 10.0)
    ]
    assert connection.terminate_calls == 0
    assert connection.kill_calls == 1
    assert connection.close_calls == 1
    assert host.state == PluginProcessState.STOPPED
    assert host.process_may_be_alive is False


def test_force_quit_fails_closed_when_process_tree_cleanup_fails():
    connection = FakeConnection()
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))
    host.start()
    host._active_operation_id = 'a' * 32
    connection.kill = lambda: (_ for _ in ()).throw(RuntimeError("tree cleanup failed"))

    with pytest.raises(PluginShutdownError, match="force-quit and reaped"):
        host.force_quit('a' * 32)

    assert host.state == PluginProcessState.FAILED
    assert host.process_may_be_alive is True
    assert "tree cleanup failed" in (host.failure or "")


def test_stop_escalates_from_graceful_shutdown_to_terminate_then_kill():
    connection = FakeConnection(waits=[
        TimeoutError("graceful timeout"),
        TimeoutError("terminate timeout"),
        0,
    ])
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))
    host.start()

    host.stop()

    assert host.state == PluginProcessState.STOPPED
    assert connection.terminate_calls == 1
    assert connection.kill_calls == 1
    assert connection.close_calls == 1


def test_stop_logs_signal_escalation_reason(caplog):
    connection = FakeConnection(waits=[
        TimeoutError("graceful timeout"),
        TimeoutError("terminate timeout"),
        0,
    ])
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))

    with caplog.at_level("WARNING", logger="vramd.plugins.host"):
        host.start()
        host.stop()

    assert "sending SIGTERM after graceful shutdown timed out" in caplog.text
    assert "sending SIGKILL after SIGTERM did not stop the process" in caplog.text
    assert "example.plugin" in caplog.text
    assert "4242" in caplog.text


def test_stop_reports_unreaped_process():
    connection = FakeConnection(waits=[
        TimeoutError("graceful timeout"),
        TimeoutError("terminate timeout"),
        TimeoutError("kill timeout"),
    ])
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))
    host.start()

    with pytest.raises(PluginShutdownError, match="could not be reaped"):
        host.stop()

    assert host.state == PluginProcessState.FAILED
    assert connection.kill_calls == 1
    assert connection.close_calls == 1


def test_start_rejects_duplicate_active_start():
    connection = FakeConnection()
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))
    host.start()

    with pytest.raises(RuntimeError, match="already active"):
        host.start()


@pytest.mark.parametrize("value", [0, -1, True, "1"])
def test_lifecycle_timeouts_must_be_positive_numbers(value):
    with pytest.raises(ValueError):
        PluginProcessHost("example.plugin", FakeLauncher(), startup_timeout=value)


def test_plugin_identifier_is_validated_before_launch():
    launcher = FakeLauncher()
    with pytest.raises(ValueError, match="plugin_id"):
        PluginProcessHost("../plugin", launcher)
    assert launcher.launched == []



def test_private_credential_channel_is_exposed_only_while_running_and_closed_with_process():
    channel = FakeChannel()
    connection = FakeConnection(credential_channel=channel)
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))

    assert host.credential_channel is None
    host.start()
    assert host.credential_channel is channel

    connection.exit_code = 0
    assert host.state == PluginProcessState.EXITED
    assert host.credential_channel is None
    assert channel.close_calls == 1



def test_private_credential_channel_closes_when_startup_handshake_fails():
    channel = FakeChannel()
    connection = FakeConnection(
        initialize_result={"protocolVersion": "incompatible"},
        credential_channel=channel,
    )
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))

    with pytest.raises(PluginStartupError):
        host.start()

    assert channel.close_calls == 1
    assert host.credential_channel is None



def test_host_passes_explicit_effective_sandbox_policy_to_launcher():
    policy = SandboxPolicy(network_access=True, environment_variables=("LANG",))
    launcher = FakeLauncher()
    host = PluginProcessHost("example.plugin", launcher, sandbox_policy=policy)

    host.start()

    assert launcher.launched == [("example.plugin", policy)]


def test_host_rejects_unresolved_or_invalid_policy_before_launch():
    launcher = FakeLauncher()
    with pytest.raises(ValueError, match="resolved SandboxPolicy"):
        PluginProcessHost("example.plugin", launcher, sandbox_policy={"network_access": True})

    assert launcher.launched == []


def test_host_dispatches_only_the_fixed_action_rpc_shape():
    connection = FakeConnection()
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))
    host.start()

    result = host.call_action("search", "query", {"query": "hello"})

    assert result == {}
    assert connection.requests[-1] == (
        "tools/call",
        {"componentId": "search", "actionId": "query", "arguments": {"query": "hello"}},
        None,
    )


def test_host_rejects_action_dispatch_when_not_running():
    connection = FakeConnection()
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))
    with pytest.raises(RuntimeError, match="must be running"):
        host.call_action("search", "query", {})
    assert connection.requests == []


def test_host_rejects_action_result_if_process_exits_during_call():
    connection = FakeConnection()
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))
    host.start()

    def exit_during_call(method, params, *, timeout):
        if method == "tools/call":
            connection.exit_code = 9
            return {"ok": True, "result": {"unsafe": "late"}}
        return {}

    connection.request = exit_during_call
    with pytest.raises(RuntimeError, match="exited during action"):
        host.call_action("search", "query", {"query": "hello"})
    assert host.state == PluginProcessState.FAILED

 

def test_unexpected_exit_logs_stderr_diagnostics_before_connection_close(caplog):
    connection = FakeConnection(
        diagnostics="Traceback:\nRuntimeError: sandbox failure"
    )
    host = PluginProcessHost("example.plugin", FakeLauncher(connection))
    host.start()
    connection.exit_code = -9

    with caplog.at_level("WARNING", logger="vramd.plugins.host"):
        assert host.state == PluginProcessState.FAILED

    assert "exited unexpectedly with code -9" in caplog.text
    assert "RuntimeError: sandbox failure" in caplog.text
    assert "\\n" in caplog.text
    assert "RuntimeError: sandbox failure" in host.failure
    assert connection.close_calls == 1
