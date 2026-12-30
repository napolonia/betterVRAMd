from __future__ import annotations

import pytest

from vramd.plugins.action_authorization import ActionAuthorizationError
from vramd.plugins.tool_availability import ToolAvailabilityService, ToolAvailabilityStore


def _manifest(*, dependencies=None):
    return {
        "plugin": {"id": "sample.plugin", "name": "Sample"},
        "components": [{
            "id": "sample.tool",
            "type": "tool",
            "name": "Sample Tool",
            "dependencies": dependencies or [],
        }],
    }


def _service(tmp_path, *, manifest=None, dependency_ready=None, runtime_ready=None):
    store = ToolAvailabilityStore(tmp_path / "availability.sqlite3")
    current = manifest or _manifest()
    service = ToolAvailabilityService(
        store,
        lambda plugin_id: current if plugin_id == "sample.plugin" else {},
        dependency_ready=dependency_ready,
        runtime_ready=runtime_ready,
    )
    return service, store


def test_tools_are_disabled_by_default(tmp_path):
    service, _store = _service(tmp_path)
    state = service.review("sample.plugin", "sample.tool", "chat-a")
    assert state["global_enabled"] is False
    assert state["chat_override"] is None
    assert state["available"] is False


def test_chat_cannot_enable_globally_disabled_tool(tmp_path):
    service, _store = _service(tmp_path)
    with pytest.raises(ActionAuthorizationError) as error:
        service.set_chat("sample.plugin", "sample.tool", "chat-a", True)
    assert error.value.code == "tool_globally_disabled"


def test_chat_can_deactivate_global_tool_without_changing_global_setting(tmp_path):
    service, store = _service(tmp_path)
    service.set_global("sample.plugin", "sample.tool", True)
    state = service.set_chat("sample.plugin", "sample.tool", "chat-a", False)
    assert state["available"] is False
    assert store.get_global("sample.plugin", "sample.tool") is True
    assert service.review("sample.plugin", "sample.tool", "chat-b")["available"] is True


def test_chat_override_is_isolated_and_can_be_cleared(tmp_path):
    service, _store = _service(tmp_path)
    service.set_global("sample.plugin", "sample.tool", True)
    service.set_chat("sample.plugin", "sample.tool", "chat-a", False)
    assert service.review("sample.plugin", "sample.tool", "chat-a")["available"] is False
    assert service.review("sample.plugin", "sample.tool", "chat-b")["available"] is True
    restored = service.set_chat("sample.plugin", "sample.tool", "chat-a", None)
    assert restored["available"] is True
    assert restored["chat_override"] is None


def test_global_disable_cannot_be_overridden_by_existing_chat_override(tmp_path):
    service, _store = _service(tmp_path)
    service.set_global("sample.plugin", "sample.tool", True)
    service.set_chat("sample.plugin", "sample.tool", "chat-a", True)
    service.set_global("sample.plugin", "sample.tool", False)
    assert service.review("sample.plugin", "sample.tool", "chat-a")["available"] is False


def test_unknown_plugin_and_non_tool_component_fail_closed(tmp_path):
    manifest = {
        "plugin": {"id": "sample.plugin"},
        "components": [{"id": "sample.integration", "type": "integration"}],
    }
    service, _store = _service(tmp_path, manifest=manifest)
    with pytest.raises(ActionAuthorizationError) as error:
        service.review("sample.plugin", "sample.integration", "chat-a")
    assert error.value.code == "unknown_plugin_component"
    with pytest.raises(ActionAuthorizationError) as missing:
        service.review("missing.plugin", "sample.tool", "chat-a")
    assert missing.value.code == "plugin_manifest_unavailable"


def test_dependency_bearing_tool_fails_closed_until_readiness_provider_confirms(tmp_path):
    service, _store = _service(
        tmp_path,
        manifest=_manifest(dependencies=[{"plugin_id": "integration.plugin", "component_id": "service"}]),
    )
    service.set_global("sample.plugin", "sample.tool", True)
    state = service.review("sample.plugin", "sample.tool", "chat-a")
    assert state["dependencies_ready"] is False
    assert state["available"] is False
    with pytest.raises(ActionAuthorizationError) as error:
        service.require_available("sample.plugin", "sample.tool", "chat-a")
    assert error.value.code == "tool_not_available"


def test_ready_dependency_provider_allows_enabled_tool(tmp_path):
    service, _store = _service(
        tmp_path,
        manifest=_manifest(dependencies=[{"plugin_id": "integration.plugin", "component_id": "service"}]),
        dependency_ready=lambda _plugin, _component, _tool: True,
    )
    service.set_global("sample.plugin", "sample.tool", True)
    assert service.require_available("sample.plugin", "sample.tool", "chat-a")["available"] is True


def test_review_exposes_effective_global_availability_and_dependency_diagnostics(tmp_path):
    details = [{
        "plugin_id": "integration.plugin",
        "component_id": "search",
        "name": "Search Integration",
        "type": "integration",
        "status": "blocked",
        "error": "service_not_running",
        "blockers": [],
    }]
    service = ToolAvailabilityService(
        ToolAvailabilityStore(tmp_path / "availability.sqlite3"),
        lambda plugin_id: _manifest(
            dependencies=[{"plugin_id": "integration.plugin", "component_id": "search"}]
        ) if plugin_id == "sample.plugin" else {},
        dependency_review=lambda *_args: {
            "ready": False, "activation_ready": True,
            "selection_ready": False, "selection_required": True,
            "selection_status": "blocked", "details": details
        },
        runtime_ready=lambda *_args: False,
    )
    state = service.set_global("sample.plugin", "sample.tool", True)

    assert state["global_enabled"] is True
    assert state["dependencies_ready"] is False
    assert state["activation_ready"] is True
    assert state["effective_global_selection_available"] is True
    assert state["dependency_details"] == details
    assert state["runtime_ready"] is False
    assert state["effective_global_available"] is False
    assert state["availability_reasons"] == [
        "dependencies_not_ready",
        "integration_selection_not_ready",
        "runtime_not_ready",
    ]


def test_activation_ready_tool_remains_selectable_when_integration_is_resolved(tmp_path):
    service = ToolAvailabilityService(
        ToolAvailabilityStore(tmp_path / "availability.sqlite3"),
        lambda _plugin: _manifest(
            dependencies=[{"plugin_id": "integration.plugin", "component_id": "search"}]
        ),
        dependency_review=lambda *_args: {
            "ready": False,
            "activation_ready": True,
            "selection_ready": True,
            "selection_required": True,
            "selection_status": "selected",
            "details": [],
        },
        runtime_ready=lambda *_args: True,
    )
    state = service.set_global("sample.plugin", "sample.tool", True)

    assert state["dependencies_ready"] is False
    assert state["activation_ready"] is True
    assert state["integration_selection_ready"] is True
    assert state["effective_global_selection_available"] is True
    assert state["effective_global_available"] is False


def test_unresolved_integration_selection_blocks_chat_selection_and_execution(tmp_path):
    service = ToolAvailabilityService(
        ToolAvailabilityStore(tmp_path / "availability.sqlite3"),
        lambda _plugin: _manifest(
            dependencies=[{"plugin_id": "integration.plugin", "component_id": "search"}]
        ),
        dependency_review=lambda *_args: {
            "ready": True,
            "selection_ready": False,
            "selection_required": True,
            "details": [{
                "type": "integration",
                "status": "ready",
                "selection": {"status": "selection_required"},
                "blockers": [],
            }],
        },
        runtime_ready=lambda *_args: True,
    )
    state = service.set_global("sample.plugin", "sample.tool", True)

    assert state["dependencies_ready"] is True
    assert state["integration_selection_required"] is True
    assert state["integration_selection_ready"] is False
    assert state["integration_selection_status"] == "selection_required"
    assert state["effective_global_selection_available"] is False
    assert state["effective_global_available"] is False
    assert "integration_selection_not_ready" in state["availability_reasons"]

    chat_state = service.set_chat("sample.plugin", "sample.tool", "chat-a", True)
    assert chat_state["chat_active"] is True
    assert chat_state["available"] is False


def test_dependency_review_failure_fails_closed(tmp_path):
    service = ToolAvailabilityService(
        ToolAvailabilityStore(tmp_path / "availability.sqlite3"),
        lambda _plugin: _manifest(),
        dependency_review=lambda *_args: (_ for _ in ()).throw(RuntimeError("catalog failed")),
    )
    state = service.set_global("sample.plugin", "sample.tool", True)

    assert state["dependencies_ready"] is False
    assert state["effective_global_selection_available"] is False
    assert state["effective_global_available"] is False
    assert "dependencies_not_ready" in state["availability_reasons"]


def test_package_runtime_readiness_blocks_execution_but_not_chat_selection(tmp_path):
    service = ToolAvailabilityService(
        ToolAvailabilityStore(tmp_path / "availability.sqlite3"),
        lambda _plugin: _manifest(),
        dependency_review=lambda *_args: {"ready": True, "details": []},
        runtime_ready=lambda *_args: False,
    )
    state = service.set_global("sample.plugin", "sample.tool", True)

    assert state["effective_global_selection_available"] is True
    assert state["effective_global_available"] is False
    assert state["runtime_ready"] is False
    assert state["availability_reasons"] == ["runtime_not_ready"]


def test_chat_availability_reasons_keep_global_and_chat_state_separate(tmp_path):
    service, _store = _service(tmp_path)
    state = service.review("sample.plugin", "sample.tool", "chat-a")

    assert state["global_enabled"] is False
    assert state["effective_global_available"] is False
    assert state["available"] is False
    assert state["availability_reasons"] == ["globally_disabled"]


@pytest.mark.parametrize("value", [1, "true", None])
def test_global_switch_requires_boolean(tmp_path, value):
    service, _store = _service(tmp_path)
    with pytest.raises(ValueError):
        service.set_global("sample.plugin", "sample.tool", value)


def test_persistence_survives_store_recreation(tmp_path):
    path = tmp_path / "availability.sqlite3"
    first = ToolAvailabilityStore(path)
    first.set_global("sample.plugin", "sample.tool", True)
    first.set_chat_override("sample.plugin", "sample.tool", "chat-a", False)
    second = ToolAvailabilityStore(path)
    assert second.effective("sample.plugin", "sample.tool", "chat-a") == {
        "plugin_id": "sample.plugin",
        "component_id": "sample.tool",
        "global_enabled": True,
        "chat_override": False,
        "available": False,
    }


def test_reinstall_generation_does_not_inherit_previous_availability(tmp_path):
    generation = ["install-one"]
    store = ToolAvailabilityStore(tmp_path / "availability.sqlite3")
    service = ToolAvailabilityService(
        store,
        lambda _plugin: _manifest(),
        installation_identity=lambda _plugin: generation[0],
    )
    service.set_global("sample.plugin", "sample.tool", True)
    assert service.review("sample.plugin", "sample.tool", "chat-a")["available"] is True

    generation[0] = "install-two"
    state = service.review("sample.plugin", "sample.tool", "chat-a")
    assert state["global_enabled"] is False
    assert state["available"] is False


def test_global_auto_start_master_is_disabled_by_default_and_persists(tmp_path):
    path = tmp_path / "availability.sqlite3"
    first = ToolAvailabilityStore(path)
    assert first.get_auto_start_enabled() is False
    assert first.set_auto_start_enabled(True) is True
    second = ToolAvailabilityStore(path)
    assert second.get_auto_start_enabled() is True
    assert second.set_auto_start_enabled(False) is False
    assert ToolAvailabilityStore(path).get_auto_start_enabled() is False


@pytest.mark.parametrize("value", [1, "true", None])
def test_global_auto_start_master_requires_boolean(tmp_path, value):
    store = ToolAvailabilityStore(tmp_path / "availability.sqlite3")
    with pytest.raises(ValueError, match="auto_start_enabled"):
        store.set_auto_start_enabled(value)


def test_tool_with_declared_runtime_is_unavailable_until_plugin_is_running(tmp_path):
    manifest = _manifest()
    manifest["runtime"] = {"entrypoint": "plugin.py"}
    states = {"running": False}
    service, _store = _service(
        tmp_path,
        manifest=manifest,
        runtime_ready=lambda _plugin, _component, _manifest, _tool: states["running"],
    )
    service.set_global("sample.plugin", "sample.tool", True)

    unavailable = service.review("sample.plugin", "sample.tool", "chat-a")
    assert unavailable["runtime_ready"] is False
    assert unavailable["available"] is False
    with pytest.raises(ActionAuthorizationError, match="not globally enabled"):
        service.require_available("sample.plugin", "sample.tool", "chat-a")

    states["running"] = True
    available = service.require_available("sample.plugin", "sample.tool", "chat-a")
    assert available["runtime_ready"] is True
    assert available["available"] is True


def test_chat_disabled_tool_remains_unavailable_when_runtime_is_running(tmp_path):
    manifest = _manifest()
    manifest["runtime"] = {"entrypoint": "plugin.py"}
    service, _store = _service(
        tmp_path,
        manifest=manifest,
        runtime_ready=lambda _plugin, _component, _manifest, _tool: True,
    )
    service.set_global("sample.plugin", "sample.tool", True)
    service.set_chat("sample.plugin", "sample.tool", "chat-a", False)

    assert service.review("sample.plugin", "sample.tool", "chat-a")["available"] is False
    assert service.review("sample.plugin", "sample.tool", "chat-b")["available"] is True


def test_any_chat_authorization_is_independent_and_persistent(tmp_path):
    path = tmp_path / "availability.sqlite3"
    first = ToolAvailabilityStore(path)
    assert first.get_any_chat_authorized("sample.plugin", "sample.tool") is False
    assert first.set_any_chat_authorized("sample.plugin", "sample.tool", True) is True

    second = ToolAvailabilityStore(path)
    assert second.get_any_chat_authorized("sample.plugin", "sample.tool") is True
    assert second.set_any_chat_authorized("sample.plugin", "sample.tool", False) is False
    assert ToolAvailabilityStore(path).get_any_chat_authorized(
        "sample.plugin", "sample.tool"
    ) is False


def test_any_chat_authorization_does_not_change_tool_availability(tmp_path):
    service, _store = _service(tmp_path)
    state = service.set_any_chat_authorized("sample.plugin", "sample.tool", True)
    assert state["any_chat_authorized"] is True
    assert state["global_enabled"] is False
    # Global Toolbox settings review has no conversation scope, so availability
    # is intentionally evaluated only when a chat is supplied.
    assert "available" not in state
    assert service.review(
        "sample.plugin", "sample.tool", "chat-a"
    )["available"] is False

    service.set_global("sample.plugin", "sample.tool", True)
    service.set_chat("sample.plugin", "sample.tool", "chat-a", False)
    state = service.review("sample.plugin", "sample.tool", "chat-a")
    assert state["any_chat_authorized"] is True
    assert state["available"] is False
    assert service.review("sample.plugin", "sample.tool", "chat-b")["available"] is True


def test_any_chat_authorization_does_not_survive_tool_reinstallation(tmp_path):
    generation = ["install-one"]
    store = ToolAvailabilityStore(tmp_path / "availability.sqlite3")
    service = ToolAvailabilityService(
        store,
        lambda _plugin: _manifest(),
        installation_identity=lambda _plugin: generation[0],
    )
    service.set_any_chat_authorized("sample.plugin", "sample.tool", True)
    assert service.any_chat_authorized("sample.plugin", "sample.tool") is True

    generation[0] = "install-two"
    assert service.any_chat_authorized("sample.plugin", "sample.tool") is False


def test_clear_chat_overrides_removes_only_the_requested_scope(tmp_path):
    store = ToolAvailabilityStore(tmp_path / "availability.sqlite3")
    store.set_chat_override("sample.plugin", "sample.tool", "cli-session-a", False)
    store.set_chat_override("sample.plugin", "sample.tool", "cli-session-b", False)
    store.set_chat_override("other.plugin", "other.tool", "cli-session-a", False)

    assert store.clear_chat_overrides("cli-session-a") == 2
    assert store.get_chat_override(
        "sample.plugin", "sample.tool", "cli-session-a"
    ) is None
    assert store.get_chat_override(
        "other.plugin", "other.tool", "cli-session-a"
    ) is None
    assert store.get_chat_override(
        "sample.plugin", "sample.tool", "cli-session-b"
    ) is False


def test_clear_chat_overrides_rejects_invalid_scope_id(tmp_path):
    store = ToolAvailabilityStore(tmp_path / "availability.sqlite3")
    with pytest.raises(ValueError, match="Invalid conversation id"):
        store.clear_chat_overrides("")
