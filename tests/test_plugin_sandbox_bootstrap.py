from __future__ import annotations

import json
from pathlib import Path

import pytest

from vramd.plugins.runtime import PluginLaunchSpec
from vramd.plugins.sandbox_bootstrap import (
    SandboxBootstrapError,
    build_sandbox_bootstrap_argv,
)
from vramd.plugins.sandbox_policy import (
    FilesystemAccess,
    FilesystemGrant,
    SandboxPolicy,
)


def _fixture(tmp_path):
    app = tmp_path / "application" / "vramd"
    app.mkdir(parents=True)
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    package = tmp_path / "plugin"
    package.mkdir()
    (package / "main.py").write_text("raise SystemExit(0)", encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    spec = PluginLaunchSpec(
        executable=str(runtime / "python"),
        argv=(str(runtime / "python"), "-I", "-B", str(package / "main.py")),
        cwd=str(package),
        entrypoint=str(package / "main.py"),
    )
    policy = SandboxPolicy(
        filesystem=(
            FilesystemGrant(str(package), FilesystemAccess.READ_ONLY),
            FilesystemGrant(str(data), FilesystemAccess.READ_WRITE),
            FilesystemGrant(str(workspace), FilesystemAccess.READ_WRITE),
        )
    )
    return app, runtime, spec, policy


def test_bootstrap_argv_applies_landlock_and_seccomp_before_plugin(tmp_path):
    app, runtime, spec, policy = _fixture(tmp_path)
    argv = build_sandbox_bootstrap_argv(
        spec, policy, application_package=app, runtime_roots=(runtime,),
        plugin_id="provider.plugin", credential_fd=9,
    )
    assert argv[:4] == (spec.executable, "-I", "-B", "-c")
    source = argv[4]
    compile(source, "<trusted-sandbox-bootstrap>", "exec")
    assert source.index("from vramd.plugins.unix_credential_channel import announce_unix_credential_channel") < source.index("apply_landlock_policy(policy)")
    assert source.index("socket.socket(fileno=fd)") < source.index("apply_seccomp_policy(")
    assert source.index("verify_single_threaded_bootstrap()") < source.index("load_seccomp_library()")
    assert source.index("load_seccomp_library()") < source.index("apply_landlock_policy(policy)")
    assert source.index("apply_landlock_policy(policy)") < source.index("apply_seccomp_policy(")
    assert source.index("announce_unix_credential_channel(endpoint, plugin_id)") < source.index("apply_seccomp_policy(")
    assert source.index("apply_seccomp_policy(") < source.index("runpy.run_path")
    assert "library=seccomp_library" in source
    assert argv[5] == str(app)
    assert argv[7:] == ("provider.plugin", spec.entrypoint, "9")
    payload = json.loads(argv[6])
    assert payload["network_access"] is False
    assert payload["process_execution"] is False
    assert {item["path"] for item in payload["filesystem"]} == {
        grant.path for grant in policy.filesystem
    } | {str(app), str(runtime)}


def test_bootstrap_rejects_invalid_plugin_id_and_descriptor(tmp_path):
    app, runtime, spec, policy = _fixture(tmp_path)
    with pytest.raises(SandboxBootstrapError, match="identifier"):
        build_sandbox_bootstrap_argv(
            spec, policy, application_package=app, runtime_roots=(runtime,),
            plugin_id="../plugin", credential_fd=9,
        )
    with pytest.raises(SandboxBootstrapError, match="descriptor"):
        build_sandbox_bootstrap_argv(
            spec, policy, application_package=app, runtime_roots=(runtime,),
            plugin_id="provider.plugin", credential_fd=True,
        )


def test_bootstrap_rejects_overlapping_application_policy_root(tmp_path):
    app, runtime, spec, policy = _fixture(tmp_path)
    with pytest.raises(ValueError, match="overlap"):
        overlapping = SandboxPolicy(
            filesystem=policy.filesystem + (
                FilesystemGrant(str(app.parent), FilesystemAccess.READ_ONLY),
            )
        )
        build_sandbox_bootstrap_argv(
            spec, overlapping, application_package=app, runtime_roots=(runtime,),
            plugin_id="provider.plugin", credential_fd=9,
        )


def test_bootstrap_requires_existing_absolute_mount_roots(tmp_path):
    app, runtime, spec, policy = _fixture(tmp_path)
    with pytest.raises(SandboxBootstrapError, match="runtime roots"):
        build_sandbox_bootstrap_argv(
            spec, policy, application_package=app,
            runtime_roots=(tmp_path / "missing",),
            plugin_id="provider.plugin", credential_fd=9,
        )



def test_network_enabled_bootstrap_grants_only_resolver_file_reads(tmp_path, monkeypatch):
    from vramd.plugins import sandbox_bootstrap

    app, runtime, spec, policy = _fixture(tmp_path)
    resolver_root = tmp_path / "host-etc"
    resolver_root.mkdir()
    resolver_files = []
    for name in ("resolv.conf", "hosts", "nsswitch.conf"):
        source = resolver_root / name
        source.write_text("test resolver configuration")
        resolver_files.append((source, Path("/etc") / name))
    monkeypatch.setattr(
        sandbox_bootstrap,
        "network_configuration_files",
        lambda: tuple(resolver_files),
    )
    network_policy = SandboxPolicy(
        filesystem=policy.filesystem,
        network_access=True,
    )

    argv = build_sandbox_bootstrap_argv(
        spec, network_policy, application_package=app, runtime_roots=(runtime,),
        plugin_id="provider.plugin", credential_fd=9,
    )
    payload = json.loads(argv[6])
    granted = {item["path"] for item in payload["filesystem"]}

    assert {str(destination) for _source, destination in resolver_files} <= granted
    assert "/etc" not in granted
