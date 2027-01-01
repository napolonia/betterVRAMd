from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock

from vramd.plugins import toolbox_runtime_owner_process as component_module
from vramd.plugins.runtime_owner_process import RuntimeOwnerBootstrapError


class _Process:
    def __init__(self):
        self.pid = 1234
        self.wait_calls = []
        self.terminated = False

    def poll(self):
        return None

    def wait(self, timeout=None):
        self.wait_calls.append(timeout)
        return 0

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.terminated = True


def test_manager_component_starts_and_stops_only_the_child_it_launched(monkeypatch, tmp_path):
    process = _Process()
    client = Mock()
    client.call.return_value = {"application_ready": True, "pid": process.pid}

    def ensure(path, *, on_spawn, client_factory):
        assert Path(path) == tmp_path / "installation_manager.json"
        on_spawn(process)
        return client

    monkeypatch.setattr(component_module, "ensure_runtime_owner", ensure)
    component = component_module.ToolboxRuntimeOwnerProcess(
        tmp_path / "installation_manager.json"
    )

    component.start()
    component.stop()

    assert [item.args for item in client.call.call_args_list] == [
        ("owner.ping",), ("owner.shutdown",)
    ]
    assert process.wait_calls == [60]
    assert not process.terminated


def test_manager_component_does_not_shutdown_an_owner_started_by_another_manager(
    monkeypatch, tmp_path
):
    client = Mock()
    client.call.return_value = {"application_ready": True}
    spawned = []

    def ensure(_path, *, on_spawn, client_factory):
        return client

    monkeypatch.setattr(component_module, "ensure_runtime_owner", ensure)
    component = component_module.ToolboxRuntimeOwnerProcess(
        tmp_path / "installation_manager.json"
    )

    component.start()
    component.stop()

    client.call.assert_not_called()
    assert spawned == []


def test_manager_component_registers_once_before_manager_start(tmp_path):
    manager = Mock()
    manager._toolbox_runtime_owner_process_component = None

    first = component_module.register_runtime_owner_component(
        manager, tmp_path / "installation_manager.json"
    )
    second = component_module.register_runtime_owner_component(
        manager, tmp_path / "installation_manager.json"
    )

    assert first is second
    manager.register_component.assert_called_once_with(
        "toolbox_runtime_owner", first
    )


def test_manager_component_does_not_shutdown_a_competing_process_that_won_launch_race(
    monkeypatch, tmp_path
):
    process = _Process()
    process.pid = 111
    client = Mock()
    client.call.return_value = {"application_ready": True, "pid": 222}

    def ensure(_path, *, on_spawn, client_factory):
        on_spawn(process)
        return client

    monkeypatch.setattr(component_module, "ensure_runtime_owner", ensure)
    component = component_module.ToolboxRuntimeOwnerProcess(
        tmp_path / "installation_manager.json"
    )

    component.start()
    component.stop()

    assert client.call.call_count == 1
    assert process.wait_calls == []
    assert not process.terminated


def test_failed_owner_startup_is_reaped_during_manager_rollback(monkeypatch, tmp_path):
    process = _Process()
    client = Mock()
    client.call.side_effect = OSError("owner never became ready")

    monkeypatch.setattr(
        component_module,
        "RuntimeOwnerClient",
        lambda *_args, **_kwargs: client,
    )

    def ensure(_path, *, on_spawn, client_factory):
        on_spawn(process)
        raise RuntimeOwnerBootstrapError("startup timed out")

    monkeypatch.setattr(component_module, "ensure_runtime_owner", ensure)
    component = component_module.ToolboxRuntimeOwnerProcess(
        tmp_path / "installation_manager.json"
    )

    import pytest
    with pytest.raises(
        RuntimeOwnerBootstrapError,
        match="startup timed out",
    ):
        component.start()

    component.stop()

    assert process.terminated
    assert process.wait_calls == [5]
