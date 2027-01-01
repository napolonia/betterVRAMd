from __future__ import annotations

from pathlib import Path
import stat
import sys
from types import SimpleNamespace

import pytest

from vramd.plugins.package_management import (
    PackageManagementService,
    PackageManagementServiceError,
)


class _StateStore:
    def __init__(self, path: Path):
        self.path = path
        self.created_plan = None

    def read_state(self):
        return {"providers": [], "consumers": [], "resources": [], "user_intents": [], "operations": []}

    def create_operation_from_plan(self, plan):
        self.created_plan = plan


def _service(tmp_path, monkeypatch, *, executable=True):
    package = tmp_path / "sample.bvrplugin"
    package.write_bytes(b"valid-package")
    registry = SimpleNamespace(
        path=tmp_path / "plugin-registry.json",
        get_entry=lambda _plugin_id: None,
    )
    state_store = _StateStore(tmp_path / "installation_manager.json")
    observed = {"recovered": False, "bootstrapped": False, "executed": False}

    monkeypatch.setattr(
        "vramd.plugins.package_management.PythonProviderEnvironmentManager",
        lambda *, interpreter: SimpleNamespace(interpreter=interpreter),
    )
    monkeypatch.setattr(
        "vramd.plugins.package_management.recover_installation_manager_operations",
        lambda *args, **kwargs: observed.__setitem__("recovered", True),
    )
    monkeypatch.setattr(
        "vramd.plugins.package_management.discover_installed_plugins",
        lambda *_args, **_kwargs: SimpleNamespace(plugins=[]),
    )
    monkeypatch.setattr(
        "vramd.plugins.package_management.bootstrap_registered_provider_graph",
        lambda **_kwargs: observed.__setitem__("bootstrapped", True),
    )
    monkeypatch.setattr(
        "vramd.plugins.package_management.inspect_package",
        lambda _path: SimpleNamespace(manifest={"plugin": {"id": "sample.search"}}),
    )
    monkeypatch.setattr(
        "vramd.plugins.package_management.build_inspected_package_install_plan",
        lambda **_kwargs: {"executable": executable, "plan_digest": "test"},
    )

    def execute(_store, plan, _path, _registry, _environment, **kwargs):
        observed["executed"] = True
        observed["progress_callback"] = kwargs.get("progress_callback")
        return {
            "registry_entry": SimpleNamespace(
                plugin_id="sample.search",
                plugin_version="1.0.0",
                installed_at="2026-12-30T00:00:00+00:00",
            )
        }

    monkeypatch.setattr(
        "vramd.plugins.package_management.execute_package_install_operation",
        execute,
    )
    service = PackageManagementService(
        registry=registry,
        plugin_root=tmp_path / "plugins",
        state_store=state_store,
        python_executable=sys.executable,
        artifact_cache=object(),
    )
    return service, package, state_store, observed


def test_package_management_service_installs_locally_with_shared_transaction(
    tmp_path, monkeypatch
):
    service, package, state_store, observed = _service(tmp_path, monkeypatch)
    progress = []

    result = service.install_package(package, progress_callback=progress.append)

    assert result == {
        "id": "sample.search",
        "version": "1.0.0",
        "installed_at": "2026-12-30T00:00:00+00:00",
        "status": "installed",
    }
    assert observed["recovered"] is True
    assert observed["bootstrapped"] is True
    assert observed["executed"] is True
    assert state_store.created_plan == {"executable": True, "plan_digest": "test"}
    assert "Validating the package manifest and contents…" in progress
    assert "Resolving required providers and installation steps…" in progress
    assert "Preparing the installation transaction…" in progress
    assert (tmp_path / "installation_manager.json.lock").is_file()


def _pending_remove(plugin_id: str) -> dict:
    return {
        "operation_id": "remove-pending",
        "operation_type": "remove",
        "phase": "cleanup_pending",
        "commit_marker": True,
        "created_at": "2026-12-30T00:00:00+00:00",
        "plan_snapshot": {
            "target": {"plugin_id": plugin_id},
            "data_policy": "delete",
        },
        "steps": [{
            "step_id": "manager_graph_remove_commit",
            "status": "completed",
            "result": {"quarantine_path": None, "quarantine_identity": None},
        }],
        "outcome": "package_removed_cleanup_pending",
    }


def test_install_allows_replacement_after_committed_removal_cleanup_stays_pending(
    tmp_path, monkeypatch
):
    service, package, state_store, observed = _service(tmp_path, monkeypatch)
    state_store.read_state = lambda: {
        "providers": [], "consumers": [], "resources": [], "user_intents": [],
        "operations": [_pending_remove("sample.search")],
    }
    recovery_calls = []
    service.recover_committed_plugin_removals = lambda: recovery_calls.append(True) or ["sample.search"]

    result = service.install_package(package)

    assert result["id"] == "sample.search"
    assert recovery_calls == [True]
    assert observed["executed"] is True
    assert state_store.created_plan == {"executable": True, "plan_digest": "test"}


def test_update_retries_and_blocks_on_same_plugin_pending_cleanup(
    tmp_path, monkeypatch
):
    service, package, state_store, observed = _update_service(tmp_path, monkeypatch)
    state = state_store.read_state()
    state["operations"] = [_pending_remove("sample.search")]
    state_store.read_state = lambda: state
    recovery_calls = []
    service.recover_committed_plugin_removals = lambda: recovery_calls.append(True) or ["sample.search"]

    with pytest.raises(PackageManagementServiceError, match="cleanup"):
        service.update_package("sample.search", package)

    assert recovery_calls == [True]
    assert observed["executed"] is False
    assert state_store.created_plan is None


def test_uninstall_planning_retries_and_blocks_on_same_plugin_pending_cleanup(
    tmp_path, monkeypatch
):
    service, _package, state_store, _observed = _service(tmp_path, monkeypatch)
    state_store.read_state = lambda: {
        "providers": [], "consumers": [], "resources": [], "user_intents": [],
        "operations": [_pending_remove("sample.search")],
    }
    recovery_calls = []
    service.recover_committed_plugin_removals = lambda: recovery_calls.append(True) or ["sample.search"]

    with pytest.raises(PackageManagementServiceError, match="cleanup"):
        service.prepare_package_removal("sample.search")

    assert recovery_calls == [True]


def test_pending_delete_data_cleanup_is_retried_and_preserved_when_secret_store_unavailable(
    tmp_path, monkeypatch
):
    from vramd.plugins.credentials import PluginCredentialError

    state_store = _StateStore(tmp_path / "installation_manager.json")
    operation = _pending_remove("sample.search")
    state_store.read_state = lambda: {
        "providers": [], "consumers": [], "resources": [], "user_intents": [],
        "operations": [operation],
    }
    transitions = []

    class Registry:
        path = tmp_path / "plugin-registry.json"

        def get_entry(self, _plugin_id):
            return None

    class ConfigStore:
        def __init__(self):
            self.deleted = []

        def _delete_plugin_config_after_uninstall(self, plugin_id):
            self.deleted.append(plugin_id)

    class CredentialStore:
        def _delete_plugin_credentials_after_uninstall(self, _plugin_id):
            raise PluginCredentialError(
                "secure_store_unavailable", "Native Secret Service is unavailable."
            )

    config_store = ConfigStore()
    service = PackageManagementService(
        registry=Registry(),
        plugin_root=tmp_path / "plugins",
        state_store=state_store,
        config_store=config_store,
        credential_store=CredentialStore(),
    )
    state_store.transition_operation = lambda *args, **kwargs: transitions.append((args, kwargs))
    monkeypatch.setattr(
        "vramd.plugins.package_management.recover_committed_uninstall",
        lambda *_args, **_kwargs: None,
    )

    pending = service.recover_committed_plugin_removals()

    assert pending == ["sample.search"]
    assert config_store.deleted == ["sample.search"]
    assert transitions[-1][0] == ("remove-pending", "cleanup_pending")
    assert transitions[-1][1]["outcome"] == "package_removed_cleanup_pending"
    with pytest.raises(PackageManagementServiceError, match="cleanup"):
        service._ensure_no_pending_cleanup("sample.search")


def test_uninstall_service_owns_transaction_data_cleanup_and_service_release(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace

    service, _package, state_store, _observed = _service(tmp_path, monkeypatch)
    state = {
        "providers": [{"installation_id": "service-1", "kind": "service"}],
        "consumers": [{
            "consumer": {"plugin_id": "sample.search", "component_id": "integration"},
            "provider_installation_id": "service-1",
        }],
        "resources": [],
        "user_intents": [],
    }
    plan = {"target": {"plugin_id": "sample.search"}}
    service._recover_and_bootstrap = lambda: None
    service.prepare_package_removal = lambda *args, **kwargs: (
        state, plan, "remove-1", "graph-digest"
    )
    committed = []
    service.commit_package_removal_graph = lambda **kwargs: committed.append(kwargs)
    transitions = []
    state_store.transition_operation = lambda *args, **kwargs: transitions.append((args, kwargs))
    releases = []

    def fake_uninstall(
        plugin_id, root, registry, *, data_policy, config_store,
        credential_store, before_registry_commit,
    ):
        before_registry_commit(tmp_path / "quarantine")
        return SimpleNamespace(
            plugin_id=plugin_id,
            status="removed",
            cleanup_path=None,
            data_policy=data_policy,
            configuration_cleanup="retained",
            credentials_cleanup="retained",
        )

    monkeypatch.setattr(
        "vramd.plugins.package_management.uninstall_plugin", fake_uninstall
    )

    outcome = service.uninstall_package(
        "sample.search",
        data_policy="retain",
        active_references=[],
        release_service_dependencies=lambda plugin, component: releases.append(
            (plugin, component)
        ),
    )

    assert outcome["result"].status == "removed"
    assert outcome["cleanup_pending"] is False
    assert outcome["operation_id"] == "remove-1"
    assert len(committed) == 1
    assert committed[0]["plan"] is plan
    assert committed[0]["expected_graph_digest"] == "graph-digest"
    assert releases == [("sample.search", "integration")]
    assert transitions == [
        (("remove-1", "complete"), {"outcome": "package_removed"})
    ]


def test_uninstall_service_marks_committed_failure_for_recovery(
    tmp_path, monkeypatch
):
    from vramd.plugins.uninstallation import PluginUninstallError

    service, _package, state_store, _observed = _service(tmp_path, monkeypatch)
    service._recover_and_bootstrap = lambda: None
    service.prepare_package_removal = lambda *args, **kwargs: (
        {"providers": [], "consumers": [], "resources": [], "user_intents": []},
        {"target": {"plugin_id": "sample.search"}},
        "remove-2",
        "digest",
    )
    transitions = []
    state_store.read_state = lambda: {
        "operations": [{"operation_id": "remove-2", "phase": "committed"}]
    }
    state_store.transition_operation = lambda *args, **kwargs: transitions.append(
        (args, kwargs)
    )
    monkeypatch.setattr(
        "vramd.plugins.package_management.uninstall_plugin",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            PluginUninstallError("recovery_required", "registry cleanup pending")
        ),
    )

    with pytest.raises(PluginUninstallError, match="registry cleanup pending"):
        service.uninstall_package("sample.search")

    assert transitions == [
        (
            ("remove-2", "cleanup_pending"),
            {
                "pending_work": [{
                    "kind": "cleanup",
                    "resource_id": "pkg_sample_search",
                    "step_id": "manager_graph_remove_commit",
                }],
                "outcome": "registry_or_package_cleanup_pending",
            },
        )
    ]


def test_package_management_service_refuses_blocked_dependency_plan(
    tmp_path, monkeypatch
):
    service, package, state_store, observed = _service(
        tmp_path, monkeypatch, executable=False
    )

    with pytest.raises(PackageManagementServiceError, match="dependencies"):
        service.install_package(package)

    assert observed["recovered"] is True
    assert observed["bootstrapped"] is True
    assert observed["executed"] is False
    assert state_store.created_plan is None


def test_package_management_service_rejects_symlink_package_source(
    tmp_path, monkeypatch
):
    service, package, _state_store, observed = _service(tmp_path, monkeypatch)
    linked = tmp_path / "linked.bvrplugin"
    linked.symlink_to(package)

    with pytest.raises(PackageManagementServiceError, match="regular, non-linked"):
        service.install_package(linked)

    assert observed["recovered"] is False
    assert observed["executed"] is False


def _update_service(tmp_path, monkeypatch, *, removal_executable=True, update_executable=True):
    package = tmp_path / "sample-update.bvrplugin"
    package.write_bytes(b"valid-update-package")
    installed_entry = SimpleNamespace(
        plugin_id="sample.search",
        plugin_version="1.0.0",
        installed_at="2026-12-01T00:00:00+00:00",
    )
    registry = SimpleNamespace(
        path=tmp_path / "plugin-registry.json",
        get_entry=lambda plugin_id: installed_entry if plugin_id == "sample.search" else None,
    )
    state_store = _StateStore(tmp_path / "installation_manager.json")
    state_store.read_state = lambda: {
        "providers": [],
        "consumers": [],
        "resources": [],
        "user_intents": [],
        "operations": [],
    }
    observed = {"recovered": False, "bootstrapped": False, "executed": False, "active_references": None}
    manifest = {
        "plugin": {"id": "sample.search", "version": "1.1.0"},
        "components": [],
    }
    discovery = SimpleNamespace(
        plugins=[
            SimpleNamespace(
                entry=installed_entry,
                manifest={"plugin": {"id": "sample.search"}, "components": []},
                status="installed",
            )
        ]
    )
    monkeypatch.setattr(
        "vramd.plugins.package_management.PythonProviderEnvironmentManager",
        lambda *, interpreter: SimpleNamespace(interpreter=interpreter),
    )
    monkeypatch.setattr(
        "vramd.plugins.package_management.ServiceArchiveEnvironmentManager",
        lambda: object(),
    )
    monkeypatch.setattr(
        "vramd.plugins.package_management.recover_installation_manager_operations",
        lambda *args, **kwargs: observed.__setitem__("recovered", True),
    )
    monkeypatch.setattr(
        "vramd.plugins.package_management.discover_installed_plugins",
        lambda *_args, **_kwargs: discovery,
    )
    monkeypatch.setattr(
        "vramd.plugins.package_management.bootstrap_registered_provider_graph",
        lambda **_kwargs: observed.__setitem__("bootstrapped", True),
    )
    monkeypatch.setattr(
        "vramd.plugins.package_management.inspect_package",
        lambda _path: SimpleNamespace(manifest=manifest),
    )
    monkeypatch.setattr(
        "vramd.plugins.package_management.build_uninstall_preview_plan",
        lambda **kwargs: (
            observed.__setitem__("active_references", kwargs["active_references"])
            or {"executable": removal_executable, "blocking_issues": [{
                "code": "in_use",
                "provider_installation_id": "service-1",
                "message": "An active consumer still uses this provider.",
            }]}
        ),
    )
    monkeypatch.setattr(
        "vramd.plugins.package_management.build_inspected_package_update_plan",
        lambda **_kwargs: {"executable": update_executable, "plan_digest": "update-test"},
    )

    def execute(_store, plan, _path, _registry, _environment, **_kwargs):
        observed["executed"] = True
        return {
            "registry_entry": SimpleNamespace(
                plugin_id="sample.search",
                plugin_version="1.1.0",
                installed_at="2026-12-30T00:00:00+00:00",
            )
        }

    monkeypatch.setattr(
        "vramd.plugins.package_management.execute_package_update_operation",
        execute,
    )
    service = PackageManagementService(
        registry=registry,
        plugin_root=tmp_path / "plugins",
        state_store=state_store,
        python_executable=sys.executable,
        artifact_cache=object(),
    )
    return service, package, state_store, observed


def test_package_management_service_updates_locally_with_shared_transaction(
    tmp_path, monkeypatch
):
    service, package, state_store, observed = _update_service(tmp_path, monkeypatch)
    active_references = [{"provider_id": "service.one", "reference_id": "active"}]

    result = service.update_package(
        "sample.search",
        package,
        active_references=active_references,
    )

    assert result.plugin_id == "sample.search"
    assert result.plugin_version == "1.1.0"
    assert observed["recovered"] is True
    assert observed["bootstrapped"] is True
    assert observed["executed"] is True
    assert observed["active_references"] == active_references
    assert state_store.created_plan == {"executable": True, "plan_digest": "update-test"}
    assert (tmp_path / "installation_manager.json.lock").is_file()


def test_package_management_service_blocks_update_when_dependency_is_active(
    tmp_path, monkeypatch
):
    service, package, state_store, observed = _update_service(
        tmp_path, monkeypatch, removal_executable=False
    )

    with pytest.raises(PackageManagementServiceError, match="active use") as caught:
        service.update_package("sample.search", package)

    assert caught.value.code == "dependency_removal_blocked"
    assert "service-1" in str(caught.value)
    assert "active consumer still uses this provider" in str(caught.value)
    assert observed["executed"] is False
    assert state_store.created_plan is None


def test_package_management_service_blocks_unexecutable_replacement_plan(
    tmp_path, monkeypatch
):
    service, package, state_store, observed = _update_service(
        tmp_path, monkeypatch, update_executable=False
    )

    with pytest.raises(PackageManagementServiceError, match="dependencies"):
        service.update_package("sample.search", package)

    assert observed["executed"] is False
    assert state_store.created_plan is None


def test_package_management_service_prepares_removal_after_executable_preview(
    tmp_path, monkeypatch
):
    service, _package, state_store, _observed = _service(tmp_path, monkeypatch)
    state = {
        "providers": [],
        "consumers": [],
        "resources": [],
        "user_intents": [],
        "operations": [],
    }
    state_store.read_state = lambda: state
    state_store.create_operation_from_plan = lambda plan: {
        "operation_id": "remove-operation"
    }
    transitions = []
    state_store.transition_operation = lambda *args, **kwargs: transitions.append(
        (args, kwargs)
    )
    ownership = [{"provider_installation_id": "provider-1"}]
    service._provider_ownership_snapshot = lambda *_args, **_kwargs: ownership
    observed = {}
    monkeypatch.setattr(
        "vramd.plugins.package_management.build_uninstall_preview_plan",
        lambda **kwargs: (
            observed.update(kwargs)
            or {
                "executable": True,
                "target": {"plugin_id": "sample.search"},
                "provider_decisions": [],
                "resource_decisions": [],
                "released_consumer_edges": [],
            }
        ),
    )
    monkeypatch.setattr(
        "vramd.plugins.package_management.manager_graph_snapshot_digest",
        lambda value: "graph-digest",
    )

    result = service.prepare_package_removal(
        "sample.search",
        data_policy="delete",
        active_references=[{"reference_id": "active-service"}],
    )

    assert result[0] is state
    assert result[1]["executable"] is True
    assert result[2:] == ("remove-operation", "graph-digest")
    assert observed["package_id"] == "sample.search"
    assert observed["provider_ownership"] == ownership
    assert observed["data_policy"] == "delete"
    assert observed["active_references"] == [{"reference_id": "active-service"}]
    assert transitions == [(("remove-operation", "applying"), {})]


def test_package_management_service_blocks_removal_before_journaling(
    tmp_path, monkeypatch
):
    service, _package, state_store, _observed = _service(tmp_path, monkeypatch)
    state_store.read_state = lambda: {
        "providers": [],
        "consumers": [],
        "resources": [],
        "user_intents": [],
        "operations": [],
    }
    service._provider_ownership_snapshot = lambda *_args, **_kwargs: []
    monkeypatch.setattr(
        "vramd.plugins.package_management.build_uninstall_preview_plan",
        lambda **_kwargs: {
            "executable": False,
            "blocking_issues": [{"code": "active_consumer"}],
        },
    )

    with pytest.raises(PackageManagementServiceError, match="active_consumer"):
        service.prepare_package_removal("sample.search")

    assert state_store.created_plan is None


def test_package_management_service_commits_removal_graph_and_quarantine_identity(
    tmp_path, monkeypatch
):
    service, _package, state_store, _observed = _service(tmp_path, monkeypatch)
    state_store.read_state = lambda: {"user_intents": [{"resource_id": "resource-1"}]}
    observed = {}
    state_store.commit_remove_operation = lambda *args, **kwargs: observed.update(kwargs)
    quarantine = tmp_path / ".bvrplugin-uninstall-sample.search-test"
    quarantine.mkdir()
    plan = {
        "target": {"plugin_id": "sample.search"},
        "provider_decisions": [
            {"provider_installation_id": "provider-1", "action": "cleanup_eligible"}
        ],
        "resource_decisions": [
            {
                "resource_id": "resource-1",
                "provider_installation_id": "provider-1",
                "action": "cleanup_eligible",
            },
            {
                "resource_id": "resource-2",
                "provider_installation_id": "provider-1",
                "action": "retain",
            },
        ],
        "released_consumer_edges": [{"edge_id": "edge-1"}],
        "data_policy": "delete",
    }

    service.commit_package_removal_graph(
        plan=plan,
        operation_id="remove-operation",
        expected_graph_digest="expected-digest",
        quarantine_path=quarantine,
    )

    assert observed["remove_consumer_edge_ids"] == ["edge-1"]
    assert observed["remove_provider_installation_ids"] == ["provider-1"]
    assert observed["remove_resource_ids"] == ["resource-1"]
    assert observed["detach_resource_ids"] == ["resource-2"]
    assert observed["remove_user_intent_resource_ids"] == ["resource-1"]
    assert observed["expected_graph_digest"] == "expected-digest"
    assert observed["commit_step"]["result"]["quarantine_path"] == str(quarantine)
    assert observed["commit_step"]["result"]["quarantine_identity"] == [
        quarantine.stat().st_dev,
        quarantine.stat().st_ino,
        stat.S_IFMT(quarantine.stat().st_mode),
    ]


def test_public_recovery_runs_under_shared_service_and_reports_unresolved_removal(
    tmp_path, monkeypatch
):
    service, _package, state_store, observed = _service(tmp_path, monkeypatch)
    state_store.read_state = lambda: {
        "providers": [], "consumers": [], "resources": [], "user_intents": [],
        "operations": [_pending_remove("sample.search")],
    }
    service.recover_committed_plugin_removals = lambda: ["sample.search"]

    pending = service.recover()

    assert observed["recovered"] is True
    assert observed["bootstrapped"] is True
    assert pending == [{
        "operation_id": "remove-pending",
        "plugin_id": "sample.search",
        "phase": "cleanup_pending",
    }]
    with pytest.raises(PackageManagementServiceError, match="remove-pending"):
        service.ensure_package_cleanup_ready("sample.search")
