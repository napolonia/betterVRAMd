from __future__ import annotations

import pytest

from vramd.plugins.action_authorization import (
    ActionApprovalStore,
    ActionAuthorizationError,
    ActionAuthorizationService,
    ActionExecutionContext,
)


def _manifest(permissions=None):
    return {
        "plugin": {"id": "sample.plugin"},
        "components": [{
            "id": "sample.tool",
            "type": "tool",
            "actions": [{
                "id": "read",
                "permissions": ["filesystem.read"] if permissions is None else permissions,
            }],
        }],
    }


def _context(scope="chat-a", scope_type="chat"):
    return ActionExecutionContext(scope_type, scope, True, True)


def _service(tmp_path, manifest=None, **kwargs):
    store = ActionApprovalStore(tmp_path / "approvals.sqlite3")
    current = manifest or _manifest()
    service = ActionAuthorizationService(
        approval_store=store,
        manifest_resolver=lambda _plugin_id: current,
        **kwargs,
    )
    return service, store, current


def test_scope_ids_accept_uuid_values_that_begin_with_a_digit(tmp_path):
    scope_id = "4f6c2b9e-6a13-4e8d-a5f0-8d9c2b1a7e63"
    context = ActionExecutionContext("chat", scope_id, True, True)
    store = ActionApprovalStore(tmp_path / "approvals.sqlite3")

    assert context.scope_id == scope_id
    assert store.list_for_scope("chat", scope_id) == []


def test_actions_require_approval_by_default_even_with_no_declared_permissions(tmp_path):
    service, _store, manifest = _service(tmp_path, _manifest([]))
    decision = service.request("sample.plugin", "sample.tool", "read", _context())
    assert not decision.allowed
    assert decision.reason == "approval_required"
    assert decision.approval_request is not None
    assert decision.approval_request.permissions == ()


def test_approve_once_is_bound_to_exact_action_and_scope_and_single_use(tmp_path):
    service, _store, _manifest_data = _service(tmp_path)
    request = service.request("sample.plugin", "sample.tool", "read", _context())
    token = service.approve_once(request.approval_request.request_id)

    assert service.consume_once(token, "sample.plugin", "sample.tool", "read", _context())
    assert not service.consume_once(token, "sample.plugin", "sample.tool", "read", _context())

    request = service.request("sample.plugin", "sample.tool", "read", _context())
    token = service.approve_once(request.approval_request.request_id)
    assert not service.consume_once(token, "sample.plugin", "sample.tool", "read", _context("chat-b"))


def test_remembered_approval_persists_but_isolated_between_scopes(tmp_path):
    service, store, _manifest_data = _service(tmp_path)
    request = service.request("sample.plugin", "sample.tool", "read", _context())
    service.remember(request.approval_request.request_id)

    restarted = ActionAuthorizationService(
        approval_store=ActionApprovalStore(tmp_path / "approvals.sqlite3"),
        manifest_resolver=lambda _plugin_id: _manifest(),
    )
    assert restarted.request("sample.plugin", "sample.tool", "read", _context()).allowed
    assert not restarted.request("sample.plugin", "sample.tool", "read", _context("chat-b")).allowed
    assert len(store.list_for_scope("chat", "chat-a")) == 1


def test_permission_contract_change_invalidates_remembered_approval(tmp_path):
    service, _store, manifest = _service(tmp_path)
    request = service.request("sample.plugin", "sample.tool", "read", _context())
    service.remember(request.approval_request.request_id)

    manifest["components"][0]["actions"][0]["permissions"] = ["filesystem.read", "filesystem.write"]
    decision = service.request("sample.plugin", "sample.tool", "read", _context())
    assert not decision.allowed
    assert decision.reason == "approval_required"


def test_revoke_takes_effect_immediately(tmp_path):
    service, _store, _manifest_data = _service(tmp_path)
    request = service.request("sample.plugin", "sample.tool", "read", _context())
    service.remember(request.approval_request.request_id)
    assert service.request("sample.plugin", "sample.tool", "read", _context()).allowed
    assert service.revoke("sample.plugin", "sample.tool", "read", "chat", "chat-a")
    assert not service.request("sample.plugin", "sample.tool", "read", _context()).allowed


def test_tool_availability_is_checked_before_approval(tmp_path):
    service, _store, _manifest_data = _service(tmp_path)
    with pytest.raises(ActionAuthorizationError) as error:
        service.request(
            "sample.plugin", "sample.tool", "read",
            ActionExecutionContext("chat", "chat-a", True, False),
        )
    assert error.value.code == "tool_not_available"


def test_automatic_action_requires_trusted_application_allowlist(tmp_path):
    service, _store, _manifest_data = _service(
        tmp_path, automatic_action=lambda plugin, component, action:
        (plugin, component, action) == ("sample.plugin", "sample.tool", "read"),
    )
    decision = service.request("sample.plugin", "sample.tool", "read", _context())
    assert decision.allowed
    assert decision.reason == "application_auto_approved"


def test_plugin_cannot_self_designate_automatic_action(tmp_path):
    manifest = _manifest()
    manifest["components"][0]["actions"][0]["auto_approve"] = True
    service, _store, _manifest_data = _service(tmp_path, manifest)
    assert not service.request("sample.plugin", "sample.tool", "read", _context()).allowed


def test_approve_once_request_cannot_be_replayed(tmp_path):
    service, _store, _manifest_data = _service(tmp_path)
    request = service.request("sample.plugin", "sample.tool", "read", _context())
    request_id = request.approval_request.request_id
    service.approve_once(request_id)
    with pytest.raises(ActionAuthorizationError) as error:
        service.approve_once(request_id)
    assert error.value.code == "approval_request_expired"


def test_unauthorized_action_is_not_dispatched(tmp_path):
    service, _store, _manifest_data = _service(tmp_path)

    class Runtime:
        called = False

        def invoke_action(self, *_args, **_kwargs):
            self.called = True
            return {"ok": True}

    runtime = Runtime()
    with pytest.raises(ActionAuthorizationError):
        service.invoke(runtime, "sample.plugin", "sample.tool", "read", {}, _context())
    assert not runtime.called

    request = service.request("sample.plugin", "sample.tool", "read", _context())
    token = service.approve_once(request.approval_request.request_id)
    assert service.invoke(
        runtime, "sample.plugin", "sample.tool", "read", {}, _context(),
        approval_token=token,
    ) == {"ok": True}
    assert runtime.called


def test_agent_approval_is_isolated_from_chat_and_other_agents(tmp_path):
    service, _store, _manifest_data = _service(tmp_path)
    agent_context = _context("agent-a", "agent")
    request = service.request("sample.plugin", "sample.tool", "read", agent_context)
    service.remember(request.approval_request.request_id)

    assert service.request("sample.plugin", "sample.tool", "read", agent_context).allowed
    assert not service.request("sample.plugin", "sample.tool", "read", _context("chat-a")).allowed
    assert not service.request(
        "sample.plugin", "sample.tool", "read", _context("agent-b", "agent")
    ).allowed


def test_pending_approval_expires_and_cannot_be_approved(tmp_path):
    now = [100.0]
    service, _store, _manifest_data = _service(tmp_path, clock=lambda: now[0])
    request = service.request("sample.plugin", "sample.tool", "read", _context())
    now[0] += 301.0

    with pytest.raises(ActionAuthorizationError) as error:
        service.approve_once(request.approval_request.request_id)
    assert error.value.code == "approval_request_expired"


def test_invalid_manifest_permission_declaration_fails_closed(tmp_path):
    manifest = _manifest()
    manifest["components"][0]["actions"][0]["permissions"] = "filesystem.read"
    service, _store, _manifest_data = _service(tmp_path, manifest)

    with pytest.raises(ActionAuthorizationError) as error:
        service.request("sample.plugin", "sample.tool", "read", _context())
    assert error.value.code == "plugin_permissions_invalid"


def test_any_chat_tool_authorization_applies_across_chat_scopes(tmp_path):
    from vramd.plugins.tool_availability import ToolAvailabilityService, ToolAvailabilityStore

    availability = ToolAvailabilityService(
        ToolAvailabilityStore(tmp_path / "tool-availability.sqlite3"),
        lambda _plugin_id: _manifest(),
    )
    service, _approval_store, _manifest_data = _service(
        tmp_path,
        any_chat_authorized=lambda plugin_id, component_id: (
            availability.any_chat_authorized(plugin_id, component_id)
        ),
    )

    assert not service.request(
        "sample.plugin", "sample.tool", "read", _context("chat-a")
    ).allowed

    availability.set_any_chat_authorized("sample.plugin", "sample.tool", True)
    for chat_id in ("chat-a", "chat-b", "chat-c"):
        decision = service.request(
            "sample.plugin", "sample.tool", "read", _context(chat_id)
        )
        assert decision.allowed
        assert decision.reason == "tool_authorized_in_any_chat"

    agent_decision = service.request(
        "sample.plugin", "sample.tool", "read", _context("agent-a", "agent")
    )
    assert not agent_decision.allowed


def test_any_chat_authorization_does_not_bypass_tool_availability(tmp_path):
    from vramd.plugins.tool_availability import ToolAvailabilityService, ToolAvailabilityStore

    availability = ToolAvailabilityService(
        ToolAvailabilityStore(tmp_path / "tool-availability.sqlite3"),
        lambda _plugin_id: _manifest(),
    )
    availability.set_any_chat_authorized("sample.plugin", "sample.tool", True)
    service, _store, _manifest_data = _service(
        tmp_path,
        any_chat_authorized=lambda plugin_id, component_id: (
            availability.any_chat_authorized(plugin_id, component_id)
        ),
    )

    with pytest.raises(ActionAuthorizationError) as error:
        service.request(
            "sample.plugin", "sample.tool", "read",
            ActionExecutionContext("chat", "chat-a", True, False),
        )
    assert error.value.code == "tool_not_available"



def test_cli_scope_remembers_approval_only_in_memory_for_one_session(tmp_path):
    service, store, _manifest_data = _service(tmp_path)
    scope_id = "cli-session-123"
    context = ActionExecutionContext("cli", scope_id, True, True)
    event_context = ActionExecutionContext(
        "cli", scope_id, True, True, "a" * 32
    )

    # CLI authorization must not consult or write the persistent approval store.
    store.has = lambda *_args: (_ for _ in ()).throw(
        AssertionError("CLI approval must not read the persistent store")
    )
    decision = service.request(
        "sample.plugin", "sample.tool", "read", event_context
    )
    assert not decision.allowed
    service.remember_for_context(
        decision.approval_request.request_id,
        "sample.plugin", "sample.tool", "read", event_context,
    )

    remembered = service.request(
        "sample.plugin", "sample.tool", "read", context
    )
    assert remembered.allowed
    assert remembered.reason == "session_remembered_approval"

    service.clear_scope("cli", scope_id)
    after_close = service.request(
        "sample.plugin", "sample.tool", "read", context
    )
    assert not after_close.allowed


def test_cli_scope_pending_approvals_are_cleared_with_session(tmp_path):
    service, _store, _manifest_data = _service(tmp_path)
    context = ActionExecutionContext("cli", "cli-session-456", True, True)
    decision = service.request(
        "sample.plugin", "sample.tool", "read", context
    )
    request_id = decision.approval_request.request_id

    service.clear_scope("cli", context.scope_id)

    with pytest.raises(ActionAuthorizationError) as error:
        service.approve_once(request_id)
    assert error.value.code == "approval_request_expired"
