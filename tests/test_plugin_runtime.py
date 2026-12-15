from __future__ import annotations

from pathlib import Path
import sys

import pytest

from vramd.plugins.runtime import (
    PluginRuntimeError,
    resolve_plugin_launch_spec,
)


def manifest(entrypoint="src/main.py"):
    return {
        "manifest_version": 1,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": "1.0.0"},
        "runtime": {"kind": "python", "entrypoint": entrypoint},
        "components": [{
            "id": "worker",
            "type": "tool",
            "name": "Worker",
            "description": "Run a task",
            "dependencies": [],
            "actions": [{
                "id": "run",
                "name": "Run",
                "description": "Run task",
                "permissions": [],
            }],
        }],
    }


def test_resolves_application_interpreter_and_package_entrypoint(tmp_path):
    package = tmp_path / "installed"
    entrypoint = package / "src" / "main.py"
    entrypoint.parent.mkdir(parents=True)
    entrypoint.write_text("raise SystemExit(0)", encoding="utf-8")

    spec = resolve_plugin_launch_spec(
        manifest(),
        install_dir=package,
        python_executable=sys.executable,
    )

    assert spec.executable == str(Path(sys.executable))
    assert spec.argv == (
        str(Path(sys.executable)),
        "-I",
        "-B",
        str(entrypoint.resolve()),
    )
    assert spec.cwd == str(package.resolve())
    assert spec.entrypoint == str(entrypoint.resolve())


def test_virtualenv_interpreter_symlink_path_is_preserved(tmp_path):
    package = tmp_path / "installed"
    package.mkdir()
    (package / "main.py").write_text("raise SystemExit(0)", encoding="utf-8")
    venv_bin = tmp_path / "venv" / "bin"
    venv_bin.mkdir(parents=True)
    interpreter_link = venv_bin / "python"
    try:
        interpreter_link.symlink_to(Path(sys.executable).resolve())
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this platform")

    spec = resolve_plugin_launch_spec(
        manifest("main.py"),
        install_dir=package,
        python_executable=interpreter_link,
    )

    assert spec.executable == str(interpreter_link)
    assert spec.argv[0] == str(interpreter_link)
    assert Path(spec.executable).resolve() == Path(sys.executable).resolve()


def test_package_cannot_choose_interpreter_or_arguments(tmp_path):
    package = tmp_path / "installed"
    package.mkdir()
    (package / "main.py").write_text("pass", encoding="utf-8")
    payload = manifest("main.py")
    payload["runtime"] = {
        "kind": "python",
        "entrypoint": "main.py",
        "executable": "/tmp/evil",
        "arguments": ["--unsafe"],
    }

    with pytest.raises(PluginRuntimeError, match="invalid"):
        resolve_plugin_launch_spec(
            payload,
            install_dir=package,
            python_executable=sys.executable,
        )


def test_runtime_requires_absolute_trusted_interpreter_and_install_directory(tmp_path):
    package = tmp_path / "installed"
    package.mkdir()
    (package / "main.py").write_text("pass", encoding="utf-8")

    with pytest.raises(PluginRuntimeError, match="absolute"):
        resolve_plugin_launch_spec(
            manifest("main.py"),
            install_dir="relative",
            python_executable=sys.executable,
        )
    with pytest.raises(PluginRuntimeError, match="absolute"):
        resolve_plugin_launch_spec(
            manifest("main.py"),
            install_dir=package,
            python_executable="python",
        )


def test_runtime_rejects_missing_entrypoint(tmp_path):
    package = tmp_path / "installed"
    package.mkdir()
    with pytest.raises(PluginRuntimeError, match="Could not safely resolve"):
        resolve_plugin_launch_spec(
            manifest("missing.py"),
            install_dir=package,
            python_executable=sys.executable,
        )


def test_runtime_rejects_symlinked_entrypoint(tmp_path):
    package = tmp_path / "installed"
    package.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("pass", encoding="utf-8")
    try:
        (package / "main.py").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this platform")

    with pytest.raises(PluginRuntimeError, match="symbolic links"):
        resolve_plugin_launch_spec(
            manifest("main.py"),
            install_dir=package,
            python_executable=sys.executable,
        )


def test_runtime_rejects_symlinked_parent_directory(tmp_path):
    package = tmp_path / "installed"
    package.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "main.py").write_text("pass", encoding="utf-8")
    try:
        (package / "src").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this platform")

    with pytest.raises(PluginRuntimeError, match="symbolic links"):
        resolve_plugin_launch_spec(
            manifest(),
            install_dir=package,
            python_executable=sys.executable,
        )


def test_runtime_rejects_symlinked_install_root(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "main.py").write_text("pass", encoding="utf-8")
    link = tmp_path / "link"
    try:
        link.symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation is unavailable on this platform")

    with pytest.raises(PluginRuntimeError, match="real directory"):
        resolve_plugin_launch_spec(
            manifest("main.py"),
            install_dir=link,
            python_executable=sys.executable,
        )


def test_runtime_rejects_non_executable_interpreter(tmp_path):
    package = tmp_path / "installed"
    package.mkdir()
    (package / "main.py").write_text("pass", encoding="utf-8")
    not_executable = tmp_path / "not-python"
    not_executable.write_text("no", encoding="utf-8")
    not_executable.chmod(0o600)

    with pytest.raises(PluginRuntimeError, match="executable file"):
        resolve_plugin_launch_spec(
            manifest("main.py"),
            install_dir=package,
            python_executable=not_executable,
        )


def test_runtime_is_not_required_for_non_executable_manifest(tmp_path):
    package = tmp_path / "installed"
    package.mkdir()
    payload = manifest("main.py")
    payload.pop("runtime")
    with pytest.raises(PluginRuntimeError, match="does not declare"):
        resolve_plugin_launch_spec(
            payload,
            install_dir=package,
            python_executable=sys.executable,
        )
