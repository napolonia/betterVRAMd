from __future__ import annotations

import json
import os
from pathlib import Path
import stat
from types import SimpleNamespace

import pytest

from vramd.plugins.components import ComponentRef, resolve_components
from vramd.plugins.integration_config import (
    IntegrationConfigError,
    IntegrationConfigStore,
)
from vramd.plugins.integrations import (
    IntegrationError,
    IntegrationInUseError,
    IntegrationInstanceRef,
)


def plugin(plugin_id, components):
    return SimpleNamespace(
        entry=SimpleNamespace(plugin_id=plugin_id),
        plugin_id=plugin_id,
        status="installed",
        manifest={
            "plugin": {"id": plugin_id, "name": plugin_id},
            "components": components,
        },
    )


def integration(component_id="search", integration_type="web.search", config_schema=None, adapter_type="mcp.stdio"):
    return {
        "id": component_id,
        "type": "integration",
        "name": component_id,
        "description": "Integration fixture",
        "dependencies": [],
        "integration_type": integration_type,
        "adapter_type": adapter_type,
        **({"config_schema": config_schema} if config_schema is not None else {}),
    }


def tool(component_id="web_search", dependency=None):
    dependency = dependency or ComponentRef("provider.plugin", "search")
    return {
        "id": component_id,
        "type": "tool",
        "name": component_id,
        "description": "Tool fixture",
        "dependencies": [
            {"plugin_id": dependency.plugin_id, "component_id": dependency.component_id}
        ],
        "actions": [],
    }


def setup_catalog(config_schema=None, adapter_type="mcp.stdio"):
    integration_ref = ComponentRef("provider.plugin", "search")
    tool_ref = ComponentRef("consumer.plugin", "web_search")
    discovery = SimpleNamespace(plugins=(
        plugin("provider.plugin", [integration(config_schema=config_schema, adapter_type=adapter_type)]),
        plugin("consumer.plugin", [tool(dependency=integration_ref)]),
    ))
    catalog = resolve_components(
        discovery, enabled_components=[integration_ref, tool_ref]
    )
    return catalog, tool_ref, integration_ref


def instance_ref(integration_ref, instance_id):
    return IntegrationInstanceRef(integration_ref, instance_id)


@pytest.mark.parametrize("adapter_type", ["builtin", "http.api"])
def test_generic_adapter_instances_can_be_configured_without_tool_consumption(
    tmp_path: Path, adapter_type: str
):
    integration_ref = ComponentRef("provider.plugin", "search")
    discovery = SimpleNamespace(plugins=(
        plugin("provider.plugin", [integration(adapter_type=adapter_type)]),
    ))
    catalog = resolve_components(discovery, enabled_components=[integration_ref])
    store = IntegrationConfigStore(tmp_path / f"{adapter_type.replace('.', '-')}.json")
    ref = instance_ref(integration_ref, "generic")

    stored = store.put_instance(
        catalog, ref, "web.search",
        config={"enabled": True, "region": "eu"},
    )

    resolution = catalog.get(integration_ref)
    assert resolution is not None
    assert resolution.component.adapter_type == adapter_type
    assert stored.instance.ref == ref
    assert stored.config == {"enabled": True, "region": "eu"}
    assert store.list_instances(catalog)[0].instance == stored.instance


def test_persists_instances_and_non_secret_configuration(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    path = tmp_path / "settings" / "integrations.json"
    store = IntegrationConfigStore(path)
    ref = instance_ref(integration_ref, "work")

    stored = store.put_instance(
        catalog, ref, "web.search",
        config={"endpoint": "https://example.invalid", "credential_reference": "bvr1_opaque"},
    )

    assert stored.instance.ref == ref
    assert stored.config["endpoint"] == "https://example.invalid"
    reopened = IntegrationConfigStore(path)
    records = reopened.list_instances(catalog)
    assert len(records) == 1
    assert records[0].instance == stored.instance
    assert records[0].config == stored.config


def test_put_instance_replaces_configuration_and_enabled_state(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    ref = instance_ref(integration_ref, "work")
    store.put_instance(catalog, ref, "web.search", config={"region": "eu"})
    store.put_instance(catalog, ref, "web.search", config={"region": "us"}, enabled=False)

    records = store.list_instances(catalog)
    assert len(records) == 1
    assert records[0].config == {"region": "us"}
    assert records[0].instance.enabled is False


@pytest.mark.parametrize("config", [
    {"api_key": "plaintext"},
    {"nested": {"client_secret": "plaintext"}},
    {"access-token": "plaintext"},
    {"authorization": "Bearer value"},
    {"credential": "plaintext"},
])
def test_rejects_secret_values_in_plaintext_configuration(tmp_path: Path, config):
    catalog, _, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    with pytest.raises(IntegrationConfigError) as error:
        store.put_instance(catalog, instance_ref(integration_ref, "work"), "web.search", config=config)
    assert error.value.code == "secret_in_plaintext_config"


def test_rejects_invalid_json_values_and_excessive_depth(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    with pytest.raises(IntegrationConfigError):
        store.put_instance(catalog, instance_ref(integration_ref, "work"), "web.search", config={"bad": float("nan")})
    nested = value = {}
    for _ in range(40):
        nested["next"] = {}
        nested = nested["next"]
    with pytest.raises(IntegrationConfigError) as error:
        store.put_instance(catalog, instance_ref(integration_ref, "work"), "web.search", config=value)
    assert error.value.code == "config_too_deep"


def test_global_default_and_chat_override_are_persisted_independently(tmp_path: Path):
    catalog, tool_ref, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    personal = instance_ref(integration_ref, "personal")
    work = instance_ref(integration_ref, "work")
    store.put_instance(catalog, personal, "web.search")
    store.put_instance(catalog, work, "web.search")

    store.set_selection(catalog, tool=tool_ref, integration=integration_ref, instance=personal)
    store.set_selection(
        catalog, tool=tool_ref, integration=integration_ref, instance=work, chat_id="chat-42"
    )

    assert store.resolve_selection(
        catalog, tool=tool_ref, integration=integration_ref
    ).selected == personal
    assert store.resolve_selection(
        catalog, tool=tool_ref, integration=integration_ref, chat_id="chat-42"
    ).selected == work
    assert store.resolve_selection(
        catalog, tool=tool_ref, integration=integration_ref, chat_id="another-chat"
    ).selected == personal
    pending = store.resolve_selection(
        catalog, tool=tool_ref, integration=integration_ref,
        chat_override=work,
    )
    assert pending.selected == work
    assert pending.source == "chat"

    reopened = IntegrationConfigStore(tmp_path / "integrations.json")
    assert reopened.resolve_selection(
        catalog, tool=tool_ref, integration=integration_ref, chat_id="chat-42"
    ).selected == work


def test_single_instance_remains_automatic_without_stored_selection(tmp_path: Path):
    catalog, tool_ref, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    only = instance_ref(integration_ref, "primary")
    store.put_instance(catalog, only, "web.search")

    result = store.resolve_selection(catalog, tool=tool_ref, integration=integration_ref)
    assert result.status == "selected"
    assert result.source == "automatic"


def test_invalid_or_disabled_explicit_selection_fails_closed(tmp_path: Path):
    catalog, tool_ref, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    personal = instance_ref(integration_ref, "personal")
    work = instance_ref(integration_ref, "work")
    store.put_instance(catalog, personal, "web.search")
    store.put_instance(catalog, work, "web.search", enabled=False)

    with pytest.raises(IntegrationConfigError) as error:
        store.set_selection(catalog, tool=tool_ref, integration=integration_ref, instance=work)
    assert error.value.code == "invalid_selection"


def test_chat_override_can_be_cleared_without_changing_global_default(tmp_path: Path):
    catalog, tool_ref, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    personal = instance_ref(integration_ref, "personal")
    work = instance_ref(integration_ref, "work")
    store.put_instance(catalog, personal, "web.search")
    store.put_instance(catalog, work, "web.search")
    store.set_selection(catalog, tool=tool_ref, integration=integration_ref, instance=personal)
    store.set_selection(catalog, tool=tool_ref, integration=integration_ref, instance=work, chat_id="chat-1")

    assert store.clear_selection(tool=tool_ref, integration=integration_ref, chat_id="chat-1")
    assert store.resolve_selection(
        catalog, tool=tool_ref, integration=integration_ref, chat_id="chat-1"
    ).selected == personal


def test_removing_instance_cleans_selection_references(tmp_path: Path):
    catalog, tool_ref, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    ref = instance_ref(integration_ref, "primary")
    store.put_instance(catalog, ref, "web.search")
    store.set_selection(catalog, tool=tool_ref, integration=integration_ref, instance=ref)
    store.set_selection(catalog, tool=tool_ref, integration=integration_ref, instance=ref, chat_id="chat-1")

    assert store.remove_instance(ref) is True
    assert store.remove_instance(ref) is False
    assert store.list_instances(catalog) == ()
    assert store.resolve_selection(
        catalog, tool=tool_ref, integration=integration_ref, chat_id="chat-1"
    ).status == "unavailable"


def test_removal_is_blocked_while_active_operations_hold_instance(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    ref = instance_ref(integration_ref, "primary")
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    store.put_instance(catalog, ref, "web.search")
    store.usage_tracker.acquire(ref)
    with pytest.raises(IntegrationInUseError):
        store.remove_instance(ref)
    assert len(store.list_instances(catalog)) == 1
    store.usage_tracker.release(ref)
    assert store.remove_instance(ref) is True


def test_refuses_to_persist_instance_not_in_enabled_catalog(tmp_path: Path):
    _, _, integration_ref = setup_catalog()
    disabled_catalog = resolve_components(
        SimpleNamespace(plugins=(
            plugin("provider.plugin", [integration()]),
            plugin("consumer.plugin", [tool(dependency=integration_ref)]),
        )),
        enabled_components=[],
    )
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    with pytest.raises(IntegrationConfigError) as error:
        store.put_instance(
            disabled_catalog, instance_ref(integration_ref, "primary"), "web.search"
        )
    assert error.value.code == "instance_catalog_mismatch"


def test_rejects_duplicate_keys_and_corrupt_store_without_overwriting(tmp_path: Path):
    path = tmp_path / "integrations.json"
    path.write_text('{"schema_version":1,"schema_version":1}', encoding="utf-8")
    store = IntegrationConfigStore(path)
    with pytest.raises(IntegrationConfigError) as error:
        store.list_instances(setup_catalog()[0])
    assert error.value.code == "store_corrupt"
    assert path.read_text(encoding="utf-8") == '{"schema_version":1,"schema_version":1}'


def test_atomic_write_failure_preserves_previous_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    catalog, _, integration_ref = setup_catalog()
    path = tmp_path / "integrations.json"
    store = IntegrationConfigStore(path)
    store.put_instance(catalog, instance_ref(integration_ref, "primary"), "web.search")
    before = path.read_text(encoding="utf-8")

    def fail_replace(source, destination):
        raise OSError("simulated failure")

    monkeypatch.setattr("vramd.plugins.integration_config.os.replace", fail_replace)
    with pytest.raises(IntegrationConfigError) as error:
        store.put_instance(catalog, instance_ref(integration_ref, "second"), "web.search")
    assert error.value.code == "store_write_failed"
    assert path.read_text(encoding="utf-8") == before


def test_private_permissions_for_store(tmp_path: Path):
    if os.name != "posix":
        pytest.skip("POSIX permission semantics required")
    catalog, _, integration_ref = setup_catalog()
    path = tmp_path / "private" / "integrations.json"
    IntegrationConfigStore(path).put_instance(
        catalog, instance_ref(integration_ref, "primary"), "web.search"
    )
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_rejects_symlinked_store_file(tmp_path: Path):
    path = tmp_path / "integrations.json"
    target = tmp_path / "target.json"
    target.write_text(json.dumps({
        "schema_version": 1, "instances": [], "global_selections": [], "chat_overrides": []
    }), encoding="utf-8")
    try:
        path.symlink_to(target)
    except (NotImplementedError, OSError):
        pytest.skip("Symbolic links are unavailable")
    store = IntegrationConfigStore(path)
    with pytest.raises(IntegrationConfigError) as error:
        store.list_instances(setup_catalog()[0])
    assert error.value.code == "unsafe_store_file"

def test_removed_instance_cannot_be_acquired_until_recreated(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    ref = instance_ref(integration_ref, "primary")
    store.put_instance(catalog, ref, "web.search")
    assert store.remove_instance(ref) is True

    with pytest.raises(IntegrationError, match="has been removed"):
        store.usage_tracker.acquire(ref)

    store.put_instance(catalog, ref, "web.search")
    store.usage_tracker.acquire(ref)
    assert store.usage_tracker.usage_count(ref) == 1


def test_put_instance_applies_declared_defaults_before_persisting(tmp_path: Path):
    schema = {
        "type": "object",
        "properties": {
            "endpoint": {"type": "string", "default": "https://search.example"},
            "options": {
                "type": "object",
                "properties": {"timeout": {"type": "integer", "default": 30}},
                "additionalProperties": False,
                "default": {},
            },
        },
        "required": ["endpoint", "options"],
        "additionalProperties": False,
    }
    catalog, _, integration_ref = setup_catalog(schema)
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    saved = store.put_instance(catalog, instance_ref(integration_ref, "primary"), "web.search")
    assert saved.config == {"endpoint": "https://search.example", "options": {"timeout": 30}}
    assert saved.config_valid is True
    assert store.list_instances(catalog)[0].config == saved.config


def test_put_instance_rejects_configuration_that_violates_schema(tmp_path: Path):
    schema = {
        "type": "object",
        "properties": {"endpoint": {"type": "string", "minLength": 1}},
        "required": ["endpoint"],
        "additionalProperties": False,
    }
    catalog, _, integration_ref = setup_catalog(schema)
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    with pytest.raises(IntegrationConfigError) as error:
        store.put_instance(catalog, instance_ref(integration_ref, "primary"), "web.search", config={"endpoint": 42})
    assert error.value.code == "config_schema_invalid"
    assert not (tmp_path / "integrations.json").exists()


def test_loading_configuration_invalidated_by_schema_change_is_flagged_not_rewritten(tmp_path: Path):
    old_schema = {
        "type": "object",
        "properties": {"endpoint": {"type": "string"}},
        "required": ["endpoint"],
        "additionalProperties": False,
    }
    new_schema = {
        "type": "object",
        "properties": {"endpoint": {"type": "integer"}},
        "required": ["endpoint"],
        "additionalProperties": False,
    }
    old_catalog, tool_ref, integration_ref = setup_catalog(old_schema)
    path = tmp_path / "integrations.json"
    store = IntegrationConfigStore(path)
    ref = instance_ref(integration_ref, "primary")
    store.put_instance(old_catalog, ref, "web.search", config={"endpoint": "https://search.example"})
    before = path.read_bytes()
    new_catalog, _, _ = setup_catalog(new_schema)
    records = IntegrationConfigStore(path).list_instances(new_catalog)
    assert len(records) == 1
    assert records[0].config == {"endpoint": "https://search.example"}
    assert records[0].config_valid is False
    assert records[0].config_issues
    selection = IntegrationConfigStore(path).resolve_selection(
        new_catalog, tool=tool_ref, integration=integration_ref
    )
    assert selection.status == "unavailable"
    assert selection.error == "configuration_migration_required"
    with pytest.raises(IntegrationConfigError) as error:
        IntegrationConfigStore(path).set_selection(
            new_catalog, tool=tool_ref, integration=integration_ref, instance=ref
        )
    assert error.value.code == "config_schema_invalid"
    assert path.read_bytes() == before


def test_schema_defaults_do_not_override_explicit_values(tmp_path: Path):
    schema = {"type": "object", "properties": {"timeout": {"type": "integer", "default": 30}}}
    catalog, _, integration_ref = setup_catalog(schema)
    saved = IntegrationConfigStore(tmp_path / "integrations.json").put_instance(
        catalog, instance_ref(integration_ref, "primary"), "web.search", config={"timeout": 12}
    )
    assert saved.config == {"timeout": 12}


def test_secret_like_schema_default_is_rejected_by_existing_secret_boundary(tmp_path: Path):
    schema = {"type": "object", "properties": {"api_key": {"type": "string", "default": "do-not-store"}}}
    catalog, _, integration_ref = setup_catalog(schema)
    with pytest.raises(IntegrationConfigError) as error:
        IntegrationConfigStore(tmp_path / "integrations.json").put_instance(
            catalog, instance_ref(integration_ref, "primary"), "web.search"
        )
    assert error.value.code == "secret_in_plaintext_config"


def test_schema_change_requires_explicit_migration_even_when_config_still_valid(tmp_path: Path):
    old_schema = {
        "type": "object",
        "properties": {"endpoint": {"type": "string"}},
        "required": ["endpoint"],
        "additionalProperties": False,
    }
    new_schema = {
        "type": "object",
        "properties": {
            "endpoint": {"type": "string"},
            "timeout": {"type": "integer", "default": 20},
        },
        "required": ["endpoint", "timeout"],
        "additionalProperties": False,
    }
    old_catalog, tool_ref, integration_ref = setup_catalog(old_schema)
    path = tmp_path / "integrations.json"
    store = IntegrationConfigStore(path)
    ref = instance_ref(integration_ref, "primary")
    store.put_instance(old_catalog, ref, "web.search", config={"endpoint": "https://search.example"})
    before = path.read_bytes()

    new_catalog, _, _ = setup_catalog(new_schema)
    stale = IntegrationConfigStore(path).list_instances(new_catalog)[0]
    assert stale.config == {"endpoint": "https://search.example"}
    assert stale.config_valid is False
    assert stale.config_needs_migration is True
    assert stale.config_schema_fingerprint

    selection = IntegrationConfigStore(path).resolve_selection(
        new_catalog, tool=tool_ref, integration=integration_ref
    )
    assert selection.status == "unavailable"
    assert selection.error == "configuration_migration_required"
    assert path.read_bytes() == before


def test_explicit_migration_applies_new_defaults_and_updates_schema_fingerprint(tmp_path: Path):
    old_schema = {
        "type": "object",
        "properties": {"endpoint": {"type": "string"}},
        "required": ["endpoint"],
        "additionalProperties": False,
    }
    new_schema = {
        "type": "object",
        "properties": {
            "endpoint": {"type": "string"},
            "timeout": {"type": "integer", "default": 20},
        },
        "required": ["endpoint", "timeout"],
        "additionalProperties": False,
    }
    old_catalog, _, integration_ref = setup_catalog(old_schema)
    path = tmp_path / "integrations.json"
    ref = instance_ref(integration_ref, "primary")
    store = IntegrationConfigStore(path)
    original = store.put_instance(
        old_catalog, ref, "web.search", config={"endpoint": "https://search.example"}
    )

    new_catalog, _, _ = setup_catalog(new_schema)
    migrated = store.migrate_instance(new_catalog, ref)
    assert migrated.config == {"endpoint": "https://search.example", "timeout": 20}
    assert migrated.config_valid is True
    assert migrated.config_needs_migration is False
    assert migrated.config_schema_fingerprint != original.config_schema_fingerprint

    loaded = IntegrationConfigStore(path).list_instances(new_catalog)[0]
    assert loaded.config_valid is True
    assert loaded.config_needs_migration is False
    assert loaded.config == migrated.config


def test_explicit_migration_accepts_reviewed_replacement_for_invalid_old_config(tmp_path: Path):
    old_schema = {"type": "object", "properties": {"endpoint": {"type": "string"}}, "required": ["endpoint"]}
    new_schema = {"type": "object", "properties": {"endpoint": {"type": "integer"}}, "required": ["endpoint"]}
    old_catalog, _, integration_ref = setup_catalog(old_schema)
    path = tmp_path / "integrations.json"
    ref = instance_ref(integration_ref, "primary")
    store = IntegrationConfigStore(path)
    store.put_instance(old_catalog, ref, "web.search", config={"endpoint": "https://old.example"})

    new_catalog, _, _ = setup_catalog(new_schema)
    with pytest.raises(IntegrationConfigError) as error:
        store.migrate_instance(new_catalog, ref)
    assert error.value.code == "config_schema_invalid"

    migrated = store.migrate_instance(new_catalog, ref, config={"endpoint": 42})
    assert migrated.config == {"endpoint": 42}
    assert migrated.config_valid is True
    assert IntegrationConfigStore(path).list_instances(new_catalog)[0].config_valid is True



def test_migration_is_blocked_while_instance_is_in_use(tmp_path: Path):
    old_schema = {"type": "object", "properties": {"endpoint": {"type": "string"}}}
    new_schema = {
        "type": "object",
        "properties": {"endpoint": {"type": "string"}, "timeout": {"type": "integer", "default": 10}},
    }
    old_catalog, _, integration_ref = setup_catalog(old_schema)
    new_catalog, _, _ = setup_catalog(new_schema)
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    ref = instance_ref(integration_ref, "primary")
    store.put_instance(old_catalog, ref, "web.search", config={"endpoint": "https://example.invalid"})
    store.usage_tracker.acquire(ref)
    with pytest.raises(IntegrationInUseError):
        store.migrate_instance(new_catalog, ref)
    store.usage_tracker.release(ref)
    assert store.list_instances(new_catalog)[0].config_needs_migration is True



class FakeBoundCredentialStore:
    def __init__(self, values):
        self.values = values

    def retrieve_secret(self, plugin_id, reference):
        try:
            return self.values[(plugin_id, reference)]
        except KeyError:
            from vramd.plugins.credentials import PluginCredentialError
            raise PluginCredentialError("credential_not_found", "Credential reference was not found.") from None


def test_integration_credential_binding_persists_only_opaque_reference_and_resolves_redacted_bundle(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    ref = instance_ref(integration_ref, "primary")
    store.put_instance(catalog, ref, "web.search")
    credential_reference = "bvr1_" + "A" * 32
    secret = b"private-api-token"
    credentials = FakeBoundCredentialStore({("provider.plugin", credential_reference): secret})

    bound = store.bind_credential(ref, "api_token", credential_reference, credentials)
    assert bound.credential_bindings == (("api_token", credential_reference),)
    persisted = (tmp_path / "integrations.json").read_text()
    assert credential_reference in persisted
    assert secret.decode() not in persisted

    reopened = IntegrationConfigStore(tmp_path / "integrations.json")
    records = reopened.list_instances(catalog)
    assert records[0].credential_bindings == (("api_token", credential_reference),)
    with reopened.resolve_credentials(catalog, ref, credentials) as resolved:
        assert resolved.names == ("api_token",)
        assert bytes(resolved.get("api_token")) == secret
        assert "private-api-token" not in repr(resolved)
    with pytest.raises(IntegrationConfigError) as closed:
        resolved.get("api_token")
    assert closed.value.code == "credentials_closed"


def test_credential_binding_rejects_reference_not_owned_by_integration_plugin(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    ref = instance_ref(integration_ref, "primary")
    store.put_instance(catalog, ref, "web.search")
    credentials = FakeBoundCredentialStore({("different.plugin", "bvr1_" + "B" * 32): b"secret"})

    with pytest.raises(IntegrationConfigError) as error:
        store.bind_credential(ref, "api_token", "bvr1_" + "B" * 32, credentials)
    assert error.value.code == "credential_reference_unavailable"


def test_put_instance_preserves_existing_credential_bindings(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    ref = instance_ref(integration_ref, "primary")
    store.put_instance(catalog, ref, "web.search")
    credential_reference = "bvr1_" + "C" * 32
    credentials = FakeBoundCredentialStore({("provider.plugin", credential_reference): b"secret"})
    store.bind_credential(ref, "api_token", credential_reference, credentials)

    updated = store.put_instance(catalog, ref, "web.search", config={"region": "eu"})
    assert updated.credential_bindings == (("api_token", credential_reference),)



def test_instance_lease_blocks_removal_until_operation_finishes(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    ref = instance_ref(integration_ref, "primary")
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    store.put_instance(catalog, ref, "web.search")

    with store.lease_instance(catalog, ref):
        assert store.usage_tracker.usage_count(ref) == 1
        with pytest.raises(IntegrationInUseError):
            store.remove_instance(ref)

    assert store.usage_tracker.usage_count(ref) == 0
    assert store.remove_instance(ref) is True


def test_instance_reconfiguration_is_blocked_while_operation_holds_lease(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    ref = instance_ref(integration_ref, "primary")
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    store.put_instance(catalog, ref, "web.search")

    with store.lease_instance(catalog, ref):
        with pytest.raises(IntegrationInUseError):
            store.put_instance(catalog, ref, "web.search", config={"region": "eu"})

    updated = store.put_instance(catalog, ref, "web.search", config={"region": "eu"})
    assert updated.config == {"region": "eu"}


def test_resolved_credentials_hold_instance_usage_lease_until_closed(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    ref = instance_ref(integration_ref, "primary")
    store.put_instance(catalog, ref, "web.search")
    credential_reference = "bvr1_" + "D" * 32
    credentials = FakeBoundCredentialStore({("provider.plugin", credential_reference): b"secret"})
    store.bind_credential(ref, "api_token", credential_reference, credentials)

    resolved = store.resolve_credentials(catalog, ref, credentials)
    with pytest.raises(IntegrationInUseError):
        store.remove_instance(ref)
    resolved.close()
    assert store.remove_instance(ref) is True


def test_failed_credential_resolution_releases_instance_usage_lease(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    ref = instance_ref(integration_ref, "primary")
    store.put_instance(catalog, ref, "web.search")
    credential_reference = "bvr1_" + "E" * 32
    valid = FakeBoundCredentialStore({("provider.plugin", credential_reference): b"secret"})
    store.bind_credential(ref, "api_token", credential_reference, valid)

    with pytest.raises(IntegrationConfigError) as error:
        store.resolve_credentials(catalog, ref, FakeBoundCredentialStore({}))
    assert error.value.code == "credential_resolution_failed"
    assert store.remove_instance(ref) is True


def test_put_instance_enforces_component_cardinality_inside_store_transaction(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    store.put_instance(
        catalog,
        instance_ref(integration_ref, "primary"),
        "web.search",
        max_instances_for_component=1,
    )

    with pytest.raises(IntegrationConfigError) as error:
        store.put_instance(
            catalog,
            instance_ref(integration_ref, "secondary"),
            "web.search",
            max_instances_for_component=1,
        )

    assert error.value.code == "integration_instance_cardinality_exceeded"
    assert [
        item.instance.ref.instance_id
        for item in store.list_instances(catalog)
    ] == ["primary"]


def test_chat_config_overlay_recursively_merges_and_isolates_chat_and_instance(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    first = instance_ref(integration_ref, "first")
    second = instance_ref(integration_ref, "second")
    base = {"endpoint": "https://base.example", "options": {"timeout": 30, "region": "eu"}, "headers": ["a", "b"]}
    store.put_instance(catalog, first, "web.search", config=base)
    store.put_instance(catalog, second, "web.search", config={"endpoint": "https://other.example"})

    effective = store.put_chat_config_overlay(
        catalog, first, chat_id="chat-a",
        overlay={"options": {"timeout": 8}, "headers": ["custom"], "nullable": None},
    )

    assert effective == {
        "endpoint": "https://base.example",
        "options": {"timeout": 8, "region": "eu"},
        "headers": ["custom"],
        "nullable": None,
    }
    assert store.resolve_effective_config(catalog, first, chat_id="chat-a") == effective
    assert store.resolve_effective_config(catalog, first, chat_id="chat-b") == base
    assert store.resolve_effective_config(catalog, second, chat_id="chat-a") == {"endpoint": "https://other.example"}
    assert store.list_instances(catalog)[0].config == base


def test_chat_config_overlay_persists_and_fingerprint_is_canonical(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    path = tmp_path / "integrations.json"
    store = IntegrationConfigStore(path)
    ref = instance_ref(integration_ref, "primary")
    store.put_instance(catalog, ref, "web.search", config={"a": 1, "b": {"x": 2}})
    store.put_chat_config_overlay(catalog, ref, chat_id="chat-1", overlay={"b": {"x": 3}})

    reopened = IntegrationConfigStore(path)
    effective = reopened.resolve_effective_config(catalog, ref, chat_id="chat-1")
    assert effective == {"a": 1, "b": {"x": 3}}
    assert reopened.effective_config_fingerprint({"b": {"x": 3}, "a": 1}) == reopened.effective_config_fingerprint(effective)


def test_clearing_one_overlay_path_restores_inheritance_and_empty_overlay_is_removed(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    path = tmp_path / "integrations.json"
    store = IntegrationConfigStore(path)
    ref = instance_ref(integration_ref, "primary")
    base = {"options": {"timeout": 30, "region": "eu"}, "endpoint": "https://base.example"}
    store.put_instance(catalog, ref, "web.search", config=base)
    store.put_chat_config_overlay(
        catalog, ref, chat_id="chat-1", overlay={"options": {"timeout": 5, "region": "us"}}
    )

    assert store.clear_chat_config_overlay_path(ref=ref, chat_id="chat-1", path=("options", "timeout"))
    assert store.resolve_effective_config(catalog, ref, chat_id="chat-1") == {
        "options": {"timeout": 30, "region": "us"}, "endpoint": "https://base.example"
    }
    assert store.clear_chat_config_overlay_path(ref=ref, chat_id="chat-1", path=("options", "region"))
    assert store.resolve_effective_config(catalog, ref, chat_id="chat-1") == base
    assert store.clear_chat_config_overlay(ref=ref, chat_id="chat-1") is False


def test_chat_config_overlay_validates_merged_configuration_against_schema(tmp_path: Path):
    schema = {
        "type": "object",
        "properties": {"endpoint": {"type": "string"}, "timeout": {"type": "integer"}},
        "required": ["endpoint", "timeout"],
        "additionalProperties": False,
    }
    catalog, _, integration_ref = setup_catalog(schema)
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    ref = instance_ref(integration_ref, "primary")
    store.put_instance(catalog, ref, "web.search", config={"endpoint": "https://base.example", "timeout": 30})

    with pytest.raises(IntegrationConfigError) as error:
        store.put_chat_config_overlay(catalog, ref, chat_id="chat-1", overlay={"timeout": "fast"})
    assert error.value.code == "config_schema_invalid"
    assert store.resolve_effective_config(catalog, ref, chat_id="chat-1")["timeout"] == 30


def test_instance_removal_and_conversation_cleanup_remove_chat_config_overlays(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    first = instance_ref(integration_ref, "first")
    second = instance_ref(integration_ref, "second")
    store.put_instance(catalog, first, "web.search")
    store.put_instance(catalog, second, "web.search")
    store.put_chat_config_overlay(catalog, first, chat_id="chat-1", overlay={"region": "eu"})
    store.put_chat_config_overlay(catalog, second, chat_id="chat-1", overlay={"region": "us"})
    store.put_chat_config_overlay(catalog, second, chat_id="chat-2", overlay={"region": "ca"})

    assert store.remove_instance(first)
    assert store.clear_chat_config_overlays("chat-1") == 1
    assert store.resolve_effective_config(catalog, second, chat_id="chat-2") == {"region": "ca"}
    assert store.clear_chat_config_overlays("chat-2") == 1


def test_schema_v1_store_is_read_without_rewrite_and_upgraded_on_next_mutation(tmp_path: Path):
    catalog, _, integration_ref = setup_catalog()
    path = tmp_path / "integrations.json"
    legacy = {
        "schema_version": 1,
        "instances": [],
        "global_selections": [],
        "chat_overrides": [],
    }
    path.write_text(json.dumps(legacy), encoding="utf-8")
    store = IntegrationConfigStore(path)
    assert store.list_instances(catalog) == ()
    assert json.loads(path.read_text(encoding="utf-8")) == legacy

    store.put_instance(catalog, instance_ref(integration_ref, "primary"), "web.search")
    upgraded = json.loads(path.read_text(encoding="utf-8"))
    assert upgraded["schema_version"] == 2
    assert upgraded["chat_config_overlays"] == []



def test_connections_can_be_managed_and_selected_while_service_dependency_is_stopped(tmp_path: Path):
    integration_ref = ComponentRef("provider.plugin", "search")
    tool_ref = ComponentRef("consumer.plugin", "web_search")
    service_ref = ComponentRef("provider.plugin", "engine")
    integration_component = integration()
    integration_component["dependencies"] = [{
        "plugin_id": service_ref.plugin_id,
        "component_id": service_ref.component_id,
    }]
    service_component = {
        "id": "engine",
        "type": "service",
        "name": "engine",
        "description": "Managed Service fixture",
        "dependencies": [],
    }
    catalog = resolve_components(
        SimpleNamespace(plugins=(
            plugin("provider.plugin", [integration_component, service_component]),
            plugin("consumer.plugin", [tool(dependency=integration_ref)]),
        )),
        enabled_components=[integration_ref, tool_ref, service_ref],
    )
    store = IntegrationConfigStore(tmp_path / "integrations.json")
    ref = instance_ref(integration_ref, "default")

    stored = store.put_instance(
        catalog, ref, "web.search", config={"region": "eu"}, require_ready=False
    )
    listed = store.list_instances_for_component(
        catalog, integration_ref, require_ready=False
    )
    store.set_selection(
        catalog, tool=tool_ref, integration=integration_ref, instance=ref
    )
    selection = store.resolve_selection(
        catalog, tool=tool_ref, integration=integration_ref
    )

    assert stored.instance.ref == ref
    assert [item.instance.ref for item in listed] == [ref]
    assert selection.status == "blocked"
    assert selection.selected == ref
    assert selection.source == "global"
