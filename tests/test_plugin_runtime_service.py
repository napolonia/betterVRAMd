from __future__ import annotations

from types import SimpleNamespace

import pytest

from vramd.plugins.runtime_service import PluginRuntimeServiceError, PluginRuntimeService
from vramd.plugins.host import PluginProcessState
from vramd.plugins.sandbox_policy import FilesystemAccess, SandboxPolicyOverrides
from vramd.plugins.sandbox_policy_store import SandboxPolicyStore


class FakeConnection:
    def __init__(self, *, initialize_result=None):
        self.initialize_result = initialize_result or {"protocolVersion": "1"}
        self.requests = []
        self.exit_code = None
        self.closed = False
        self.terminate_calls = 0
        self.kill_calls = 0

    @property
    def pid(self):
        return 7312

    def request(self, method, params, *, timeout):
        self.requests.append(method)
        if method == "initialize":
            return self.initialize_result
        return {}

    def notify(self, method, params=None):
        pass

    @property
    def credential_channel(self):
        return None

    def poll(self):
        return self.exit_code

    def wait(self, *, timeout):
        self.exit_code = 0
        return 0

    def terminate(self):
        self.terminate_calls += 1

    def kill(self):
        self.kill_calls += 1

    def close(self):
        self.closed = True


class FakeLauncher:
    def __init__(self):
        self.connections = []
        self.launches = []

    def launch(self, plugin_id, policy):
        connection = FakeConnection()
        self.connections.append(connection)
        self.launches.append((plugin_id, policy))
        return connection


@pytest.fixture
def launch_context():
    return SimpleNamespace(
        plugin_package="/managed/plugins/example.plugin",
        plugin_data="/managed/data/example.plugin",
        plugin_workspace="/managed/workspaces/example.plugin",
        manifest={
            "plugin": {"id": "example.plugin"},
            "components": [{
                "id": "search",
                "type": "tool",
                "actions": [{
                    "id": "query",
                    "input_schema": {
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                        "required": ["query"],
                        "additionalProperties": False,
                    },
                }],
            }],
        },
    )


def test_runtime_is_disabled_without_constructing_a_launcher():
    service = PluginRuntimeService(enabled=False)

    assert service.availability.enabled is False
    assert service.availability.available is False
    assert service.snapshot()["plugins"] == {}
    with pytest.raises(PluginRuntimeServiceError, match="disabled"):
        service.start("example.plugin")


def test_enabled_runtime_without_launcher_fails_closed():
    service = PluginRuntimeService(enabled=True, unavailable_reason="No sandbox support.")

    assert service.availability.enabled is True
    assert service.availability.available is False
    with pytest.raises(PluginRuntimeServiceError) as error:
        service.start("example.plugin")
    assert error.value.code == "plugin_sandbox_unavailable"


def test_start_builds_restrictive_policy_and_reports_only_safe_process_state(launch_context):
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: launch_context,
        launcher=launcher,
    )

    result = service.start("example.plugin")

    assert result == {
        "plugin_id": "example.plugin",
        "state": "running",
        "pid": 7312,
        "exit_code": None,
        "cleanup_pending": False,
        "failure": None,
    }
    plugin_id, policy = launcher.launches[0]
    assert plugin_id == "example.plugin"
    assert [(grant.path, grant.access) for grant in policy.filesystem] == [
        (launch_context.plugin_package, FilesystemAccess.READ_ONLY),
        (launch_context.plugin_data, FilesystemAccess.READ_WRITE),
        (launch_context.plugin_workspace, FilesystemAccess.READ_WRITE),
    ]
    assert policy.network_access is False
    assert policy.process_execution is False
    assert policy.environment_variables == ()
    assert "plugin_package" not in str(service.snapshot())


def test_runtime_applies_persisted_global_defaults_and_plugin_overrides(launch_context, tmp_path):
    store = SandboxPolicyStore(tmp_path / "sandbox-policy.json")
    store.set_global_defaults(
        SandboxPolicyOverrides(network_access=True, process_execution=True)
    )
    store.set_plugin_overrides(
        "example.plugin", SandboxPolicyOverrides(network_access=False)
    )
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: launch_context,
        launcher=launcher,
        policy_store=store,
    )

    service.start("example.plugin")

    _, policy = launcher.launches[0]
    assert policy.network_access is False
    assert policy.process_execution is True
    assert [(grant.path, grant.access) for grant in policy.filesystem] == [
        (launch_context.plugin_package, FilesystemAccess.READ_ONLY),
        (launch_context.plugin_data, FilesystemAccess.READ_WRITE),
        (launch_context.plugin_workspace, FilesystemAccess.READ_WRITE),
    ]


def test_runtime_policy_store_failure_blocks_launch(launch_context, tmp_path):
    path = tmp_path / "sandbox-policy.json"
    path.write_text("{broken", encoding="utf-8")
    store = SandboxPolicyStore(path)
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: launch_context,
        launcher=launcher,
        policy_store=store,
    )

    with pytest.raises(PluginRuntimeServiceError) as error:
        service.start("example.plugin")

    assert error.value.code == "plugin_start_failed"
    assert launcher.launches == []
    assert service.status("example.plugin")["state"] == "stopped"


def test_update_mutation_guard_stops_running_plugin_before_package_change(launch_context):
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: launch_context,
        launcher=launcher,
    )
    service.start("example.plugin")

    with service.mutation_guard("example.plugin", stop_if_active=True):
        assert service.status("example.plugin")["state"] == PluginProcessState.STOPPED.value
        assert launcher.connections[0].requests == ["initialize", "shutdown"]

    assert service.status("example.plugin")["state"] == PluginProcessState.STOPPED.value
    assert launcher.connections[0].closed is True


def test_default_mutation_guard_still_rejects_running_plugin(launch_context):
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: launch_context,
        launcher=launcher,
    )
    service.start("example.plugin")

    with pytest.raises(PluginRuntimeServiceError) as error:
        with service.mutation_guard("example.plugin"):
            pass

    assert error.value.code == "plugin_active"
    assert service.status("example.plugin")["state"] == PluginProcessState.RUNNING.value


def test_stop_and_close_reap_owned_plugin_hosts(launch_context):
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: launch_context,
        launcher=launcher,
    )
    service.start("example.plugin")

    result = service.stop("example.plugin")
    assert result["state"] == PluginProcessState.STOPPED.value
    assert launcher.connections[0].requests == ["initialize", "shutdown"]
    assert launcher.connections[0].closed is True

    service.start("example.plugin")
    service.close()
    assert launcher.connections[1].closed is True
    assert service.availability.available is False
    with pytest.raises(PluginRuntimeServiceError):
        service.start("example.plugin")


def test_duplicate_start_is_rejected_without_second_process(launch_context):
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: launch_context,
        launcher=launcher,
    )
    service.start("example.plugin")

    with pytest.raises(PluginRuntimeServiceError) as error:
        service.start("example.plugin")

    assert error.value.code == "plugin_already_active"
    assert len(launcher.launches) == 1


def test_invalid_plugin_identifier_is_rejected_before_resolver_or_launcher(launch_context):
    launcher = FakeLauncher()
    resolver_calls = []
    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: resolver_calls.append(plugin_id) or launch_context,
        launcher=launcher,
    )

    with pytest.raises(PluginRuntimeServiceError) as error:
        service.start("../example")

    assert error.value.code == "invalid_plugin_id"
    assert resolver_calls == []
    assert launcher.launches == []


def test_policy_resolution_failure_does_not_report_running(launch_context):
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: launch_context,
        launcher=launcher,
        policy_factory=lambda context: (_ for _ in ()).throw(RuntimeError("bad policy")),
    )

    with pytest.raises(PluginRuntimeServiceError) as error:
        service.start("example.plugin")

    assert error.value.code == "plugin_start_failed"
    assert service.status("example.plugin")["state"] == "stopped"
    assert launcher.launches == []



def test_application_config_keeps_plugin_runtime_disabled_by_default():
    from vramd.core.config import TOML_MAPPING, VRAMdConfig

    config = VRAMdConfig()

    assert config.plugin_runtime_enabled is False
    assert config.plugin_cgroup_root is None
    assert TOML_MAPPING["plugins"] == {
        "runtime_enabled": "plugin_runtime_enabled",
        "data_directory": "plugin_data_directory",
        "workspace_directory": "plugin_workspace_directory",
        "cgroup_root": "plugin_cgroup_root",
    }



def test_failed_plugin_handshake_is_cleaned_up_and_reported_as_failed(launch_context):
    connection = FakeConnection(initialize_result={"protocolVersion": "incompatible"})

    class FailingLauncher:
        def launch(self, plugin_id, policy):
            return connection

    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: launch_context,
        launcher=FailingLauncher(),
    )

    with pytest.raises(PluginRuntimeServiceError) as error:
        service.start("example.plugin")

    assert error.value.code == "plugin_start_failed"
    assert connection.terminate_calls == 1
    assert connection.closed is True
    assert service.status("example.plugin")["state"] == "failed"



def test_application_factory_refuses_unsupported_platform_without_fallback(monkeypatch, tmp_path):
    import vramd.plugins.runtime_service as runtime_service

    monkeypatch.setattr(runtime_service.sys, "platform", "win32")
    service = PluginRuntimeService.from_application(
        enabled=True,
        registry=object(),
        plugin_root=tmp_path / "plugins",
        python_executable=tmp_path / "python",
        application_package=tmp_path / "vramd",
        runtime_roots=(tmp_path,),
        data_root=tmp_path / "data",
        workspace_root=tmp_path / "workspace",
    )

    assert service.availability.enabled is True
    assert service.availability.available is False
    with pytest.raises(PluginRuntimeServiceError) as error:
        service.start("example.plugin")
    assert error.value.code == "plugin_sandbox_unavailable"



def test_active_state_tracks_host_and_clears_after_stop(launch_context):
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: launch_context,
        launcher=launcher,
    )

    assert service.is_active("example.plugin") is False
    service.start("example.plugin")
    assert service.is_active("example.plugin") is True
    service.stop("example.plugin")
    assert service.is_active("example.plugin") is False



def test_plugin_runtime_toml_settings_are_loaded(tmp_path):
    from vramd.core.config import load_config

    config_file = tmp_path / "config.toml"
    config_file.write_text(
        "[plugins]\n"
        "runtime_enabled = true\n"
        'data_directory = "' + str(tmp_path / "private-data") + '"\n'
        'workspace_directory = "' + str(tmp_path / "private-workspaces") + '"\n'
        'cgroup_root = "' + str(tmp_path / "delegated-cgroup") + '"\n',
        encoding="utf-8",
    )

    config = load_config(config_file, include_user_overrides=False)

    assert config.plugin_runtime_enabled is True
    assert config.plugin_data_directory == tmp_path / "private-data"
    assert config.plugin_workspace_directory == tmp_path / "private-workspaces"
    assert config.plugin_cgroup_root == tmp_path / "delegated-cgroup"



def test_package_mutation_guard_refuses_to_run_while_plugin_is_active(launch_context):
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: launch_context,
        launcher=launcher,
    )
    service.start("example.plugin")

    with pytest.raises(PluginRuntimeServiceError) as error:
        with service.mutation_guard("example.plugin"):
            pytest.fail("active plugin package mutation must not proceed")

    assert error.value.code == "plugin_active"



def test_unreaped_startup_process_blocks_restart_and_package_mutation(launch_context):
    class UnreapedConnection(FakeConnection):
        def wait(self, *, timeout):
            raise TimeoutError("process did not exit")

    connection = UnreapedConnection(initialize_result={"protocolVersion": "incompatible"})

    class UnreapedLauncher:
        def launch(self, plugin_id, policy):
            return connection

    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: launch_context,
        launcher=UnreapedLauncher(),
    )

    with pytest.raises(PluginRuntimeServiceError) as start_error:
        service.start("example.plugin")
    assert start_error.value.code == "plugin_start_failed"
    assert connection.terminate_calls == 1
    assert connection.kill_calls == 1
    assert service.is_active("example.plugin") is True
    assert service.status("example.plugin")["cleanup_pending"] is True

    with pytest.raises(PluginRuntimeServiceError) as restart_error:
        service.start("example.plugin")
    assert restart_error.value.code == "plugin_process_unreaped"

    with pytest.raises(PluginRuntimeServiceError) as mutation_error:
        with service.mutation_guard("example.plugin"):
            pytest.fail("package mutation must remain blocked")
    assert mutation_error.value.code == "plugin_active"



def test_stop_all_is_reusable_for_api_restart(launch_context):
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: launch_context,
        launcher=launcher,
    )

    service.start("example.plugin")
    service.stop_all()
    assert service.status("example.plugin")["state"] == "stopped"
    assert service.availability.available is True

    service.start("example.plugin")
    assert len(launcher.launches) == 2
    service.close()


def test_operation_force_quit_remains_reachable_during_component_stop(launch_context):
    import threading

    launcher = FakeLauncher()
    released = []
    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: launch_context,
        launcher=launcher,
        service_stop_callback=lambda plugin_id: released.append(plugin_id),
    )
    service.start("example.plugin")
    host = service._hosts["example.plugin"]
    host._active_operation_id = "a" * 32
    stop_entered = threading.Event()
    release_stop = threading.Event()
    stop_results = []

    def blocked_stop():
        stop_entered.set()
        assert release_stop.wait(timeout=3)

    host.stop = blocked_stop
    stop_thread = threading.Thread(
        target=lambda: stop_results.append(service.stop("example.plugin"))
    )
    stop_thread.start()
    assert stop_entered.wait(timeout=2)

    force_result = service.force_quit("example.plugin", "a" * 32)
    release_stop.set()
    stop_thread.join(timeout=3)

    assert not stop_thread.is_alive()
    assert force_result["state"] == PluginProcessState.STOPPED.value
    assert stop_results[0]["state"] == PluginProcessState.STOPPED.value
    assert released == ["example.plugin"]
    service.close()


def test_invoke_action_validates_manifest_and_returns_bounded_result(launch_context):
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True, resolver=lambda plugin_id: launch_context, launcher=launcher,
    )
    service.start("example.plugin")
    connection = launcher.connections[0]
    connection.request = lambda method, params, *, timeout: {
        "ok": True, "result": {"items": ["one", "two"]}
    } if method == "tools/call" else {}

    result = service.invoke_action(
        "example.plugin", "search", "query", {"query": "hello"},
        operation_id="a" * 32,
    )

    assert result == {"ok": True, "result": {"items": ["one", "two"]}}


def test_invoke_action_rejects_unknown_component_and_action_before_rpc(launch_context):
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True, resolver=lambda plugin_id: launch_context, launcher=launcher,
    )
    service.start("example.plugin")
    connection = launcher.connections[0]

    with pytest.raises(PluginRuntimeServiceError) as component_error:
        service.invoke_action("example.plugin", "missing", "query", {"query": "x"})
    assert component_error.value.code == "unknown_plugin_component"
    assert connection.requests == ["initialize"]

    with pytest.raises(PluginRuntimeServiceError) as action_error:
        service.invoke_action("example.plugin", "search", "missing", {"query": "x"})
    assert action_error.value.code == "unknown_plugin_action"
    assert connection.requests == ["initialize"]


def test_invoke_action_rejects_arguments_outside_installed_schema(launch_context):
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True, resolver=lambda plugin_id: launch_context, launcher=launcher,
    )
    service.start("example.plugin")

    with pytest.raises(PluginRuntimeServiceError) as error:
        service.invoke_action("example.plugin", "search", "query", {"query": 42})
    assert error.value.code == "invalid_action_arguments"
    assert launcher.connections[0].requests == ["initialize"]


def test_invoke_action_requires_running_plugin_and_waits_without_deadline(launch_context):
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True, resolver=lambda plugin_id: launch_context, launcher=launcher,
    )
    with pytest.raises(PluginRuntimeServiceError) as stopped:
        service.invoke_action("example.plugin", "search", "query", {"query": "x"})
    assert stopped.value.code == "plugin_not_running"

    service.start("example.plugin")
    connection = launcher.connections[0]
    observed_timeouts = []

    def action_request(method, params, *, timeout):
        connection.requests.append(method)
        observed_timeouts.append(timeout)
        return {"ok": True, "result": {"message": "done"}} if method == "tools/call" else {}

    connection.request = action_request
    assert service.invoke_action(
        "example.plugin", "search", "query", {"query": "x"}
    ) == {"ok": True, "result": {"message": "done"}}
    assert observed_timeouts == [None]


def test_invoke_action_rejects_malformed_and_oversized_results(launch_context):
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True, resolver=lambda plugin_id: launch_context, launcher=launcher,
    )
    service.start("example.plugin")
    connection = launcher.connections[0]

    connection.request = lambda method, params, *, timeout: [] if method == "tools/call" else {}
    with pytest.raises(PluginRuntimeServiceError) as malformed:
        service.invoke_action("example.plugin", "search", "query", {"query": "x"})
    assert malformed.value.code == "invalid_plugin_action_response"

    connection.request = lambda method, params, *, timeout: {
        "ok": True, "result": "x" * (1024 * 1024 + 1)
    } if method == "tools/call" else {}
    with pytest.raises(PluginRuntimeServiceError) as oversized:
        service.invoke_action("example.plugin", "search", "query", {"query": "x"})
    assert oversized.value.code == "action_result_too_large"


def test_invoke_action_does_not_report_success_when_process_exits_during_call(launch_context):
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True, resolver=lambda plugin_id: launch_context, launcher=launcher,
    )
    service.start("example.plugin")
    connection = launcher.connections[0]

    def exit_during_call(method, params, *, timeout):
        if method == "tools/call":
            connection.exit_code = 7
            return {"ok": True, "result": {"late": True}}
        return {}

    connection.request = exit_during_call
    with pytest.raises(PluginRuntimeServiceError) as error:
        service.invoke_action("example.plugin", "search", "query", {"query": "x"})
    assert error.value.code == "plugin_action_failed"
    assert service.status("example.plugin")["state"] == "failed"


def test_action_payloads_reject_python_values_that_json_would_coerce(launch_context):
    launcher = FakeLauncher()
    service = PluginRuntimeService(
        enabled=True, resolver=lambda plugin_id: launch_context, launcher=launcher,
    )
    service.start("example.plugin")

    with pytest.raises(PluginRuntimeServiceError) as tuple_error:
        service.invoke_action(
            "example.plugin", "search", "query", {"query": ("not", "json")}
        )
    assert tuple_error.value.code == "invalid_action_arguments"

    connection = launcher.connections[0]
    connection.request = lambda method, params, *, timeout: {
        "ok": True, "result": ("not", "json")
    } if method == "tools/call" else {}
    with pytest.raises(PluginRuntimeServiceError) as result_error:
        service.invoke_action("example.plugin", "search", "query", {"query": "x"})
    assert result_error.value.code == "invalid_action_result"


def test_service_dependencies_start_before_plugin_and_release_after_stop(launch_context):
    events = []
    launcher = FakeLauncher()

    class OrderedLauncher(FakeLauncher):
        def launch(self, plugin_id, policy):
            events.append("plugin-launch")
            return super().launch(plugin_id, policy)

    launcher = OrderedLauncher()
    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: (events.append("resolve") or launch_context),
        launcher=launcher,
        service_start_callback=lambda plugin_id: events.append("service-start"),
        service_stop_callback=lambda plugin_id: events.append("service-stop"),
    )

    service.start("example.plugin")
    assert events == ["service-start", "resolve", "plugin-launch"]

    service.stop("example.plugin")
    assert events[-1] == "service-stop"


def test_failed_plugin_start_releases_services_started_for_that_plugin(launch_context):
    events = []

    class FailingLauncher:
        def launch(self, plugin_id, policy):
            raise RuntimeError("controlled plugin launch failure")

    service = PluginRuntimeService(
        enabled=True,
        resolver=lambda plugin_id: launch_context,
        launcher=FailingLauncher(),
        service_start_callback=lambda plugin_id: events.append("service-start"),
        service_stop_callback=lambda plugin_id: events.append("service-stop"),
    )

    with pytest.raises(PluginRuntimeServiceError) as error:
        service.start("example.plugin")

    assert error.value.code == "plugin_start_failed"
    assert events == ["service-start", "service-stop"]
