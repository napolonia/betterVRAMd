from __future__ import annotations

import os
from pathlib import Path
import subprocess

import pytest

from vramd.plugins import runtime_owner_process as process_module


pytestmark = pytest.mark.skipif(os.name != "posix", reason="Detached owner bootstrap is POSIX-only")


class _Client:
    def __init__(self, path, outcomes):
        self.path = Path(path)
        self.outcomes = outcomes
        self.calls = 0

    def call(self, operation):
        assert operation == "owner.ping"
        self.calls += 1
        outcome = self.outcomes.pop(0) if self.outcomes else True
        if isinstance(outcome, Exception):
            raise outcome
        return {"application_ready": True}


class _Process:
    def __init__(self, exit_code=None):
        self.exit_code = exit_code
        self.poll_calls = 0

    def poll(self):
        self.poll_calls += 1
        return self.exit_code


def test_ensure_runtime_owner_attaches_without_spawning_when_ping_succeeds(tmp_path):
    client = _Client(tmp_path / "installation_manager.json", [True])
    spawned = []

    result = process_module.ensure_runtime_owner(
        client.path,
        client_factory=lambda _path: client,
        popen_factory=lambda *args, **kwargs: spawned.append((args, kwargs)),
    )

    assert result is client
    assert client.calls == 1
    assert spawned == []


def test_ensure_runtime_owner_launches_detached_child_and_waits_for_ping(
    monkeypatch, tmp_path
):
    client = _Client(
        tmp_path / "installation_manager.json",
        [OSError("not ready"), OSError("not ready"), True],
    )
    process = _Process()
    spawned = []
    owned_processes = []

    def popen(command, **kwargs):
        spawned.append((command, kwargs))
        return process

    monkeypatch.setattr(process_module.time, "sleep", lambda _seconds: None)
    result = process_module.ensure_runtime_owner(
        client.path,
        timeout=1,
        client_factory=lambda _path: client,
        popen_factory=popen,
        on_spawn=owned_processes.append,
    )

    assert result is client
    assert client.calls == 3
    assert len(spawned) == 1
    command, kwargs = spawned[0]
    assert command[:3] == [
        process_module.sys.executable,
        "-m",
        "vramd.plugins.runtime_owner_process",
    ]
    assert command[-2:] == ["--state-path", str(client.path)]
    assert kwargs["stdin"] is subprocess.DEVNULL
    assert kwargs["stdout"] is subprocess.DEVNULL
    assert kwargs["stderr"] is subprocess.DEVNULL
    assert kwargs["close_fds"] is True
    assert kwargs["start_new_session"] is True
    assert owned_processes == [process]


def test_ensure_runtime_owner_rechecks_ping_when_spawned_child_exits(
    tmp_path,
):
    client = _Client(
        tmp_path / "installation_manager.json",
        [OSError("not ready"), OSError("child lost startup race"), True],
    )
    process = _Process(exit_code=1)

    result = process_module.ensure_runtime_owner(
        client.path,
        client_factory=lambda _path: client,
        popen_factory=lambda *_args, **_kwargs: process,
    )

    assert result is client
    assert client.calls == 3


def test_ensure_runtime_owner_reports_child_startup_failure(tmp_path):
    client = _Client(
        tmp_path / "installation_manager.json",
        [OSError("not ready"), OSError("endpoint unavailable"), OSError("endpoint still unavailable")],
    )
    process = _Process(exit_code=7)

    with pytest.raises(
        process_module.RuntimeOwnerBootstrapError,
        match="exit code 7",
    ):
        process_module.ensure_runtime_owner(
            tmp_path / "installation_manager.json",
            client_factory=lambda _path: client,
            popen_factory=lambda *_args, **_kwargs: process,
        )


def test_ensure_runtime_owner_does_not_terminate_unconfirmed_child(
    monkeypatch, tmp_path
):
    client = _Client(
        tmp_path / "installation_manager.json",
        [OSError("not ready")] + [OSError("still not ready") for _ in range(10)],
    )
    process = _Process()

    def expire(_seconds):
        monkeypatch.setattr(process_module.time, "monotonic", lambda: 10.0)

    monkeypatch.setattr(process_module.time, "monotonic", lambda: 0.0)
    monkeypatch.setattr(process_module.time, "sleep", expire)

    with pytest.raises(
        process_module.RuntimeOwnerBootstrapError,
        match="process was left untouched",
    ):
        process_module.ensure_runtime_owner(
            tmp_path / "installation_manager.json",
            timeout=0.1,
            poll_interval=0.1,
            client_factory=lambda _path: client,
            popen_factory=lambda *_args, **_kwargs: process,
        )

    assert process.poll_calls == 1


def test_ensure_runtime_owner_validates_timeout_before_launch(tmp_path):
    spawned = []
    with pytest.raises(ValueError, match="positive finite"):
        process_module.ensure_runtime_owner(
            tmp_path / "installation_manager.json",
            timeout=float("nan"),
            client_factory=lambda path: _Client(path, [OSError("offline")]),
            popen_factory=lambda *args, **kwargs: spawned.append(args),
        )
    assert spawned == []



def test_connect_runtime_owner_only_attaches_to_an_already_started_owner(tmp_path):
    client = _Client(tmp_path / "installation_manager.json", [True])
    spawned = []

    result = process_module.connect_runtime_owner(
        client.path,
        client_factory=lambda _path: client,
    )

    assert result is client
    assert client.calls == 1
    assert spawned == []


def test_connect_runtime_owner_fails_without_launching_when_owner_is_absent(tmp_path):
    client = _Client(
        tmp_path / "installation_manager.json",
        [OSError("owner unavailable")],
    )

    with pytest.raises(
        process_module.RuntimeOwnerBootstrapError,
        match="manager has not started",
    ):
        process_module.connect_runtime_owner(
            client.path,
            client_factory=lambda _path: client,
        )

    assert client.calls == 1
