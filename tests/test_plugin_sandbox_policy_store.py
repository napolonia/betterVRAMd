from __future__ import annotations

import json
import os

import pytest

from vramd.plugins.sandbox_policy import (
    FilesystemAccess,
    FilesystemGrant,
    SandboxPolicy,
    SandboxPolicyOverrides,
    SandboxResourceLimits,
)
from vramd.plugins.sandbox_policy_store import (
    SandboxPolicyStore,
    SandboxPolicyStoreError,
    default_sandbox_policy_path,
)


def test_policy_store_defaults_are_empty_and_use_application_config_path(tmp_path):
    store = SandboxPolicyStore(tmp_path / "sandbox-policy.json")

    snapshot = store.snapshot()

    assert snapshot == {"global_defaults": SandboxPolicyOverrides(), "plugins": {}}
    assert default_sandbox_policy_path().name == "sandbox-policy.json"


def test_policy_store_persists_global_defaults_and_plugin_overrides(tmp_path):
    path = tmp_path / "config" / "sandbox-policy.json"
    store = SandboxPolicyStore(path)
    global_defaults = SandboxPolicyOverrides(
        network_access=True,
        environment_variables=("LANG",),
        resource_limits=SandboxResourceLimits(open_files=256, cpu_seconds=60),
    )
    plugin_override = SandboxPolicyOverrides(
        network_access=False,
        resource_limits=SandboxResourceLimits(open_files=128),
    )

    store.set_global_defaults(global_defaults)
    store.set_plugin_overrides("example.plugin", plugin_override)

    reopened = SandboxPolicyStore(path)
    snapshot = reopened.snapshot()
    assert snapshot["global_defaults"] == global_defaults
    assert snapshot["plugins"]["example.plugin"] == plugin_override
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700


def test_policy_resolution_uses_baseline_then_global_then_plugin_override(tmp_path):
    store = SandboxPolicyStore(tmp_path / "sandbox-policy.json")
    baseline = SandboxPolicy(
        filesystem=(
            FilesystemGrant("/managed/package", FilesystemAccess.READ_ONLY),
            FilesystemGrant("/managed/data", FilesystemAccess.READ_WRITE),
            FilesystemGrant("/managed/workspace", FilesystemAccess.READ_WRITE),
        ),
        network_access=False,
        process_execution=False,
    )
    store.set_global_defaults(
        SandboxPolicyOverrides(network_access=True, process_execution=True)
    )
    store.set_plugin_overrides(
        "example.plugin", SandboxPolicyOverrides(network_access=False)
    )

    effective = store.resolve(baseline, "example.plugin")

    assert effective.network_access is False
    assert effective.process_execution is True
    assert effective.filesystem == baseline.filesystem


def test_saving_empty_plugin_override_restores_inheritance(tmp_path):
    store = SandboxPolicyStore(tmp_path / "sandbox-policy.json")
    store.set_global_defaults(SandboxPolicyOverrides(network_access=True))
    store.set_plugin_overrides("example.plugin", SandboxPolicyOverrides(network_access=False))

    store.set_plugin_overrides("example.plugin", SandboxPolicyOverrides())

    assert "example.plugin" not in store.snapshot()["plugins"]
    assert store.resolve(SandboxPolicy(), "example.plugin").network_access is True


def test_clearing_plugin_override_restores_inheritance(tmp_path):
    store = SandboxPolicyStore(tmp_path / "sandbox-policy.json")
    store.set_global_defaults(SandboxPolicyOverrides(network_access=True))
    store.set_plugin_overrides("example.plugin", SandboxPolicyOverrides(network_access=False))

    assert store.clear_plugin_overrides("example.plugin") is True
    assert store.clear_plugin_overrides("example.plugin") is False
    assert store.resolve(SandboxPolicy(), "example.plugin").network_access is True


@pytest.mark.parametrize(
    "plugin_id",
    ["", "../escape", "Example.Plugin", "bad/id"],
)
def test_policy_store_rejects_invalid_plugin_ids(tmp_path, plugin_id):
    store = SandboxPolicyStore(tmp_path / "sandbox-policy.json")
    with pytest.raises(SandboxPolicyStoreError) as error:
        store.set_plugin_overrides(plugin_id, SandboxPolicyOverrides(network_access=True))
    assert error.value.code == "invalid_plugin_id"


def test_policy_store_rejects_direct_unsupported_override_objects(tmp_path):
    store = SandboxPolicyStore(tmp_path / "sandbox-policy.json")

    with pytest.raises(SandboxPolicyStoreError) as error:
        store.set_global_defaults(SandboxPolicyOverrides(device_access=True))
    assert error.value.code == "unsupported_policy"


def test_policy_store_rejects_filesystem_and_unsupported_capability_overrides(tmp_path):
    store = SandboxPolicyStore(tmp_path / "sandbox-policy.json")
    path = tmp_path / "sandbox-policy.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "schema_version": 1,
        "global_defaults": {"filesystem": []},
        "plugins": {},
    }), encoding="utf-8")

    with pytest.raises(SandboxPolicyStoreError) as error:
        store.snapshot()
    assert error.value.code == "policy_corrupt"


@pytest.mark.parametrize(
    "payload",
    [
        '{"schema_version":1,"global_defaults":{},"global_defaults":{},"plugins":{}}',
        '{"schema_version":99,"global_defaults":{},"plugins":{}}',
        '{"schema_version":1,"global_defaults":{"network_access":"yes"},"plugins":{}}',
        '{"schema_version":1,"global_defaults":{"environment_variables":["PATH=bad"]},"plugins":{}}',
        '{"schema_version":1,"global_defaults":{"resource_limits":{"open_files":0}},"plugins":{}}',
    ],
)
def test_policy_store_rejects_corrupt_or_invalid_json(tmp_path, payload):
    path = tmp_path / "sandbox-policy.json"
    path.write_text(payload, encoding="utf-8")
    store = SandboxPolicyStore(path)

    with pytest.raises(SandboxPolicyStoreError):
        store.snapshot()


def test_policy_store_refuses_symlinked_policy_file(tmp_path):
    target = tmp_path / "target.json"
    target.write_text('{"schema_version":1,"global_defaults":{},"plugins":{}}', encoding="utf-8")
    path = tmp_path / "sandbox-policy.json"
    try:
        path.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable")
    store = SandboxPolicyStore(path)

    with pytest.raises(SandboxPolicyStoreError) as error:
        store.snapshot()
    assert error.value.code == "unsafe_policy_file"


def test_policy_store_does_not_replace_corrupt_existing_data(tmp_path):
    path = tmp_path / "sandbox-policy.json"
    path.write_text("{broken", encoding="utf-8")
    store = SandboxPolicyStore(path)

    with pytest.raises(SandboxPolicyStoreError):
        store.set_global_defaults(SandboxPolicyOverrides(network_access=True))
    assert path.read_text(encoding="utf-8") == "{broken"
