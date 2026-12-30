from __future__ import annotations

from pathlib import Path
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
    registry = SimpleNamespace(path=tmp_path / "plugin-registry.json")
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
            or {"executable": removal_executable, "blocking_issues": [{"code": "in_use"}]}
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

    with pytest.raises(PackageManagementServiceError, match="active use"):
        service.update_package("sample.search", package)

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
