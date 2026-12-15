from __future__ import annotations

import pytest

from vramd.plugins.sandbox_policy import (
    FilesystemAccess,
    FilesystemGrant,
    SandboxPolicy,
    SandboxPolicyError,
    SandboxPolicyOverrides,
    SandboxResourceLimits,
    default_sandbox_policy,
    resolve_sandbox_policy,
)


def test_default_policy_is_restrictive_and_scopes_filesystem_access(tmp_path):
    package = tmp_path / "package"
    data = tmp_path / "data"
    workspace = tmp_path / "plugin-workspace"
    policy = default_sandbox_policy(
        plugin_package=str(package),
        plugin_data=str(data),
        plugin_workspace=str(workspace),
    )

    assert policy.filesystem == (
        FilesystemGrant(str(package), FilesystemAccess.READ_ONLY),
        FilesystemGrant(str(data), FilesystemAccess.READ_WRITE),
        FilesystemGrant(str(workspace), FilesystemAccess.READ_WRITE),
    )
    assert policy.network_access is False
    assert policy.process_execution is False
    assert policy.environment_variables == ()
    assert policy.system_information is False
    assert policy.device_access is False
    assert policy.clipboard_access is False
    assert policy.desktop_automation is False


def test_plugin_override_changes_only_explicit_fields_and_inherits_new_defaults(tmp_path):
    global_policy = default_sandbox_policy(
        plugin_package=str(tmp_path / "package"),
        plugin_data=str(tmp_path / "data"),
        plugin_workspace=str(tmp_path / "workspace"),
    )
    override = SandboxPolicyOverrides(network_access=True, environment_variables=("LANG",))

    effective = resolve_sandbox_policy(global_policy, override)
    assert effective.network_access is True
    assert effective.environment_variables == ("LANG",)
    assert effective.filesystem == global_policy.filesystem
    assert effective.process_execution is False

    changed_global = SandboxPolicy(
        filesystem=global_policy.filesystem,
        network_access=False,
        process_execution=False,
        environment_variables=("SYSTEMROOT",),
        system_information=True,
        device_access=False,
        clipboard_access=False,
        desktop_automation=False,
    )
    inherited = resolve_sandbox_policy(changed_global, SandboxPolicyOverrides(network_access=None))
    assert inherited.environment_variables == ("SYSTEMROOT",)
    assert inherited.system_information is True


def test_explicit_empty_override_removes_inherited_environment_access():
    global_policy = SandboxPolicy(environment_variables=("PATH", "LANG"))
    effective = resolve_sandbox_policy(
        global_policy,
        SandboxPolicyOverrides(environment_variables=()),
    )
    assert effective.environment_variables == ()


def test_plugin_can_explicitly_return_to_global_defaults_by_using_empty_overrides():
    global_policy = SandboxPolicy(network_access=True)
    customized = resolve_sandbox_policy(
        global_policy,
        SandboxPolicyOverrides(network_access=False),
    )
    reset = resolve_sandbox_policy(global_policy, SandboxPolicyOverrides())
    assert customized.network_access is False
    assert reset.network_access is True


@pytest.mark.parametrize("path", ["relative/path", "../escape", "/safe/../escape", ""])
def test_filesystem_grants_reject_relative_or_traversal_paths(path):
    with pytest.raises(SandboxPolicyError):
        FilesystemGrant(path, FilesystemAccess.READ_ONLY)


def test_filesystem_grants_reject_invalid_access():
    with pytest.raises(SandboxPolicyError):
        FilesystemGrant("/workspace", "read_write")


def test_policy_rejects_overlapping_filesystem_grants(tmp_path):
    root = tmp_path / "workspace"
    child = root / "subdir"
    with pytest.raises(SandboxPolicyError, match="overlap"):
        SandboxPolicy(filesystem=(
            FilesystemGrant(str(root), FilesystemAccess.READ_WRITE),
            FilesystemGrant(str(child), FilesystemAccess.READ_ONLY),
        ))


def test_policy_rejects_duplicate_normalized_filesystem_roots(tmp_path):
    root = tmp_path / "workspace"
    with pytest.raises(SandboxPolicyError, match="unique"):
        SandboxPolicy(filesystem=(
            FilesystemGrant(str(root), FilesystemAccess.READ_ONLY),
            FilesystemGrant(str(root / "."), FilesystemAccess.READ_WRITE),
        ))


@pytest.mark.parametrize("value", [True, 0, -1, 1.5, "100"])
def test_resource_limits_require_positive_integers_or_none(value):
    with pytest.raises(SandboxPolicyError):
        SandboxResourceLimits(memory_bytes=value)


def test_environment_allowlist_rejects_invalid_and_duplicate_names():
    with pytest.raises(SandboxPolicyError):
        SandboxPolicy(environment_variables=("PATH", "PATH"))
    with pytest.raises(SandboxPolicyError):
        SandboxPolicy(environment_variables=("PATH=secret",))


def test_boolean_permissions_require_actual_booleans():
    with pytest.raises(SandboxPolicyError):
        SandboxPolicy(network_access=1)


def test_override_rejects_invalid_types():
    with pytest.raises(SandboxPolicyError):
        SandboxPolicyOverrides(network_access=1)
    with pytest.raises(SandboxPolicyError):
        SandboxPolicyOverrides(environment_variables=["PATH"])


def test_invalid_global_policy_fails_closed():
    with pytest.raises(SandboxPolicyError):
        resolve_sandbox_policy({}, None)
