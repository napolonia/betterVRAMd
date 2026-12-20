from __future__ import annotations

import os
from pathlib import Path
import stat
import subprocess
import sys

import pytest

import vramd.plugins.python_provider_environment as environment_module
from vramd.plugins.python_lockfile import validate_python_lockfile
from vramd.plugins.python_provider_environment import (
    PythonProviderEnvironmentError,
    PythonProviderEnvironmentManager,
    default_python_provider_environment_root,
)


def empty_lockfile():
    return validate_python_lockfile({
        "lock_version": 1,
        "source": "https://pypi.org",
        "artifacts": [],
    })


def make_manager(root: Path, *, interpreter: str | os.PathLike[str] = sys.executable):
    return PythonProviderEnvironmentManager(root, interpreter=interpreter)


def test_default_provider_environment_root_is_separate_from_artifact_cache(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    root = default_python_provider_environment_root()
    assert root == tmp_path / "config" / "bettervramd" / "provider-environments"
    assert root != tmp_path / "cache" / "bettervramd" / "python-artifacts"


def test_location_identity_maps_only_beneath_provider_root(tmp_path: Path):
    manager = make_manager(tmp_path / "provider-root")
    assert manager.environment_path_for("provider-a/runtime") == (
        tmp_path / "provider-root" / "providers" / "provider-a" / "runtime"
    )
    for invalid in ("", "../escape", "/absolute", "a//b", "a/../b", "a\\b", "."):
        with pytest.raises(PythonProviderEnvironmentError) as error:
            manager.environment_path_for(invalid)
        assert error.value.code == "invalid_location_id"


def test_rejects_invalid_manager_identities_before_creating_staging(tmp_path: Path):
    manager = make_manager(tmp_path / "provider-root")
    with pytest.raises(PythonProviderEnvironmentError) as error:
        manager.stage(
            provider_installation_id="../escape",
            operation_id="operation_001",
            location_id="provider-a",
            lockfile=empty_lockfile(),
        )
    assert error.value.code == "invalid_identity"
    assert not manager.root.exists()


def test_rejects_noncanonical_or_constructed_lockfile(tmp_path: Path):
    from vramd.plugins.python_lockfile import ValidatedPythonLockfile

    manager = make_manager(tmp_path / "provider-root")
    invalid = ValidatedPythonLockfile(
        lock_version=1,
        source="https://attacker.invalid",
        artifacts=(),
    )
    with pytest.raises(PythonProviderEnvironmentError) as error:
        manager.stage(
            provider_installation_id="provider_001",
            operation_id="operation_001",
            location_id="provider-001",
            lockfile=invalid,
        )
    assert error.value.code == "invalid_lockfile"
    assert not manager.root.exists()


def test_rejects_incompatible_interpreter_before_creating_manager_directories(tmp_path: Path, monkeypatch):
    manager = make_manager(tmp_path / "provider-root")
    monkeypatch.setattr(
        environment_module,
        "_run_json",
        lambda *_args, **_kwargs: {
            "implementation": "cpython",
            "version": [3, 13, 9],
            "platform": "linux-x86_64",
            "machine": "x86_64",
        },
    )
    with pytest.raises(PythonProviderEnvironmentError) as error:
        manager.stage(
            provider_installation_id="provider_001",
            operation_id="operation_001",
            location_id="provider-001",
            lockfile=empty_lockfile(),
        )
    assert error.value.code == "unsupported_interpreter"
    assert not manager.root.exists()


def test_rejects_symlinked_manager_root(tmp_path: Path):
    actual = tmp_path / "actual"
    actual.mkdir()
    linked = tmp_path / "linked"
    try:
        linked.symlink_to(actual, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks are unavailable")

    manager = make_manager(linked)
    with pytest.raises(PythonProviderEnvironmentError) as error:
        manager.stage(
            provider_installation_id="provider_001",
            operation_id="operation_001",
            location_id="provider-001",
            lockfile=empty_lockfile(),
        )
    assert error.value.code == "unsafe_directory"
    assert list(actual.iterdir()) == []


@pytest.mark.skipif(
    os.name != "posix" or sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 14),
    reason="provider environments currently target Linux CPython 3.14",
)
def test_stages_real_empty_isolated_venv_without_pip_or_system_packages(tmp_path: Path):
    manager = make_manager(tmp_path / "provider-root")
    staged = manager.stage(
        provider_installation_id="provider_001",
        operation_id="operation_001",
        location_id="provider-001",
        lockfile=empty_lockfile(),
    )

    assert staged.path == tmp_path / "provider-root" / ".staging" / "operation_001--provider_001"
    assert staged.path.is_dir()
    assert staged.python_executable.is_file()
    assert staged.python_executable.exists()
    assert staged.purelib.is_relative_to(staged.path.resolve())
    assert staged.platlib.is_relative_to(staged.path.resolve())
    assert staged.purelib.is_dir()
    assert staged.platlib.is_dir()
    assert staged.lockfile.artifacts == ()
    assert "include-system-site-packages = false" in (
        staged.path / "pyvenv.cfg"
    ).read_text(encoding="utf-8")
    assert not tuple((staged.path / "bin").glob("pip*"))
    assert not (staged.purelib / "pip").exists()
    assert manager.environment_path_for("provider-001") == (
        tmp_path / "provider-root" / "providers" / "provider-001"
    )
    assert not manager.environment_path_for("provider-001").exists()


@pytest.mark.skipif(
    os.name != "posix" or sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 14),
    reason="provider environments currently target Linux CPython 3.14",
)
def test_environment_creation_failure_removes_only_its_staging_directory(tmp_path: Path, monkeypatch):
    manager = make_manager(tmp_path / "provider-root")
    real_run = subprocess.run

    def fail_venv_creation(command, *args, **kwargs):
        if len(command) > 4 and "EnvBuilder" in command[4]:
            raise subprocess.CalledProcessError(1, command, stderr="simulated venv failure")
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(environment_module.subprocess, "run", fail_venv_creation)
    with pytest.raises(PythonProviderEnvironmentError) as error:
        manager.stage(
            provider_installation_id="provider_001",
            operation_id="operation_001",
            location_id="provider-001",
            lockfile=empty_lockfile(),
        )
    assert error.value.code == "environment_create_failed"
    assert list((manager.root / ".staging").iterdir()) == []
    assert not manager.environment_path_for("provider-001").exists()


def test_staging_identity_is_unique_and_existing_stage_is_never_reused(tmp_path: Path, monkeypatch):
    manager = make_manager(tmp_path / "provider-root")
    monkeypatch.setattr(
        environment_module,
        "_validate_interpreter",
        lambda _interpreter: {
            "implementation": "cpython",
            "version": [3, 14, 4],
            "platform": "linux-x86_64",
            "machine": "x86_64",
        },
    )
    staging_root = manager.root / ".staging"
    staging_root.mkdir(parents=True)
    existing = staging_root / "operation_001--provider_001"
    existing.mkdir()
    with pytest.raises(PythonProviderEnvironmentError) as error:
        manager.stage(
            provider_installation_id="provider_001",
            operation_id="operation_001",
            location_id="provider-001",
            lockfile=empty_lockfile(),
        )
    assert error.value.code == "staging_exists"
    assert existing.is_dir()


def test_staging_identity_callback_runs_before_environment_creation(tmp_path: Path, monkeypatch):
    manager = make_manager(tmp_path / "provider-root")
    monkeypatch.setattr(
        environment_module,
        "_validate_interpreter",
        lambda _interpreter: {"implementation": "cpython", "version": [3, 14, 4],
                              "platform": "linux-x86_64", "machine": "x86_64"},
    )
    captured = {}
    progress = []

    def fake_run(command, **_kwargs):
        stage = Path(command[-1])
        assert captured["path"] == stage
        stage_bin = stage / "bin"
        stage_purelib = stage / "lib" / "python3.14" / "site-packages"
        stage_bin.mkdir()
        stage_purelib.mkdir(parents=True)
        (stage_bin / "python").write_text("placeholder", encoding="utf-8")
        assert captured["identity"] == (
            stage.stat().st_dev, stage.stat().st_ino, stat.S_IFMT(stage.stat().st_mode)
        )
        (stage / "pyvenv.cfg").write_text("include-system-site-packages = false\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(environment_module.subprocess, "run", fake_run)
    monkeypatch.setattr(
        environment_module,
        "_validate_environment_paths",
        lambda stage, _interpreter: (
            stage / "bin" / "python",
            stage / "lib" / "python3.14" / "site-packages",
            stage / "lib" / "python3.14" / "site-packages",
        ),
    )

    def persist(path, identity):
        captured["path"] = path
        captured["identity"] = identity

    staged = manager.stage(
        provider_installation_id="provider_001",
        operation_id="operation_001",
        location_id="provider-001",
        lockfile=empty_lockfile(),
        on_staging_created=persist,
        progress_callback=progress.append,
    )
    assert "Checking the Python interpreter" in progress[0]
    assert "Creating the isolated Python environment" in progress[1]
    assert "Verifying the isolated Python environment" in progress[2]
    assert staged.path == captured["path"]
    assert staged.path.is_dir()
    assert len(captured["identity"]) == 3
    manager.rollback_staged(staged)


def test_staging_identity_callback_failure_removes_only_new_stage(tmp_path: Path, monkeypatch):
    manager = make_manager(tmp_path / "provider-root")
    monkeypatch.setattr(
        environment_module,
        "_validate_interpreter",
        lambda _interpreter: {"implementation": "cpython", "version": [3, 14, 4],
                              "platform": "linux-x86_64", "machine": "x86_64"},
    )
    unrelated = manager.root / ".staging" / "unrelated"
    unrelated.mkdir(parents=True)

    def fail_persist(_path, _identity):
        raise RuntimeError("simulated journal write failure")

    with pytest.raises(RuntimeError, match="simulated journal write failure"):
        manager.stage(
            provider_installation_id="provider_001",
            operation_id="operation_001",
            location_id="provider-001",
            lockfile=empty_lockfile(),
            on_staging_created=fail_persist,
        )

    assert list((manager.root / ".staging").iterdir()) == [unrelated]
