from __future__ import annotations

from types import SimpleNamespace

import pytest

from vramd.plugins.components import ComponentRef, resolve_components
from vramd.plugins.integrations import (
    IntegrationError,
    IntegrationInUseError,
    IntegrationInstance,
    IntegrationInstanceRef,
    IntegrationUsageTracker,
    resolve_integration_selection,
    validate_integration_instances,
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


def integration(component_id, integration_type="web.search"):
    return {
        "id": component_id,
        "type": "integration",
        "name": component_id,
        "description": "Integration test fixture",
        "dependencies": [],
        "integration_type": integration_type,
    }


def tool(component_id, dependency):
    return {
        "id": component_id,
        "type": "tool",
        "name": component_id,
        "description": "Tool test fixture",
        "dependencies": [
            {"plugin_id": dependency.plugin_id, "component_id": dependency.component_id}
        ],
        "actions": [],
    }


def setup_catalog(*, two_integrations=False):
    integration_ref = ComponentRef("provider.plugin", "search")
    tool_ref = ComponentRef("consumer.plugin", "web_search")
    plugins = [
        plugin("provider.plugin", [integration("search")]),
        plugin("consumer.plugin", [tool("web_search", integration_ref)]),
    ]
    enabled = [integration_ref, tool_ref]
    if two_integrations:
        second_ref = ComponentRef("second.plugin", "search")
        plugins.append(plugin("second.plugin", [integration("search")]))
        enabled.append(second_ref)
    catalog = resolve_components(
        SimpleNamespace(plugins=tuple(plugins)), enabled_components=enabled
    )
    return catalog, tool_ref, integration_ref


def instance(component, instance_id, *, enabled=True, integration_type="web.search"):
    ref = IntegrationInstanceRef(component, instance_id)
    return IntegrationInstance(ref, integration_type, enabled)


def test_component_catalog_preserves_declared_adapter_type():
    integration_component = integration("search", integration_type="web.search")
    integration_component["adapter_type"] = "http.api"
    catalog = resolve_components(
        SimpleNamespace(plugins=(plugin("provider.plugin", [integration_component]),)),
        enabled_components=[ComponentRef("provider.plugin", "search")],
    )

    resolution = catalog.get(ComponentRef("provider.plugin", "search"))

    assert resolution is not None
    assert resolution.component.integration_type == "web.search"
    assert resolution.component.adapter_type == "http.api"


def test_single_enabled_instance_is_selected_automatically():
    catalog, tool_ref, integration_ref = setup_catalog()
    only = instance(integration_ref, "primary")

    result = resolve_integration_selection(
        catalog, [only], tool=tool_ref, integration=integration_ref
    )

    assert result.status == "selected"
    assert result.selected == only.ref
    assert result.source == "automatic"
    assert result.candidates == (only.ref,)


def test_multiple_instances_require_explicit_selection():
    catalog, tool_ref, integration_ref = setup_catalog()
    first = instance(integration_ref, "personal")
    second = instance(integration_ref, "work")

    result = resolve_integration_selection(
        catalog, [second, first], tool=tool_ref, integration=integration_ref
    )

    assert result.status == "selection_required"
    assert result.selected is None
    assert result.candidates == (first.ref, second.ref)
    assert result.error == "multiple_compatible_instances"


def test_global_selection_resolves_multiple_instances():
    catalog, tool_ref, integration_ref = setup_catalog()
    first = instance(integration_ref, "personal")
    second = instance(integration_ref, "work")

    result = resolve_integration_selection(
        catalog, [first, second], tool=tool_ref, integration=integration_ref,
        global_selection=second.ref,
    )

    assert result.status == "selected"
    assert result.selected == second.ref
    assert result.source == "global"


def test_chat_override_takes_precedence_without_mutating_global_default():
    catalog, tool_ref, integration_ref = setup_catalog()
    first = instance(integration_ref, "personal")
    second = instance(integration_ref, "work")
    global_default = first.ref

    result = resolve_integration_selection(
        catalog, [first, second], tool=tool_ref, integration=integration_ref,
        global_selection=global_default, chat_override=second.ref,
    )

    assert result.selected == second.ref
    assert result.source == "chat"
    assert global_default == first.ref


def test_invalid_chat_override_does_not_fall_back_to_global_default():
    catalog, tool_ref, integration_ref = setup_catalog()
    first = instance(integration_ref, "personal")
    wrong_component = IntegrationInstanceRef(
        ComponentRef("other.plugin", "search"), "work"
    )

    result = resolve_integration_selection(
        catalog, [first], tool=tool_ref, integration=integration_ref,
        global_selection=first.ref, chat_override=wrong_component,
    )

    assert result.status == "invalid_selection"
    assert result.selected is None
    assert result.source == "chat"


def test_disabled_instances_are_unavailable_even_when_service_dependency_is_blocked():
    integration_ref = ComponentRef("provider.plugin", "search")
    service_ref = ComponentRef("provider.plugin", "engine")
    tool_ref = ComponentRef("consumer.plugin", "web_search")
    integration_component = integration("search")
    integration_component["dependencies"] = [{
        "plugin_id": service_ref.plugin_id,
        "component_id": service_ref.component_id,
    }]
    service_component = {
        "id": "engine", "type": "service", "name": "Engine",
        "dependencies": [],
    }
    plugins = [
        plugin("provider.plugin", [integration_component, service_component]),
        plugin("consumer.plugin", [tool("web_search", integration_ref)]),
    ]
    catalog = resolve_components(
        SimpleNamespace(plugins=tuple(plugins)),
        enabled_components=[integration_ref, service_ref, tool_ref],
    )
    disabled = instance(integration_ref, "offline", enabled=False)

    result = resolve_integration_selection(
        catalog, [disabled], tool=tool_ref, integration=integration_ref
    )

    assert result.status == "unavailable"
    assert result.candidates == ()
    assert result.error == "no_enabled_instance"


def test_disabled_instances_are_not_candidates():
    catalog, tool_ref, integration_ref = setup_catalog()
    disabled = instance(integration_ref, "offline", enabled=False)

    result = resolve_integration_selection(
        catalog, [disabled], tool=tool_ref, integration=integration_ref
    )

    assert result.status == "unavailable"
    assert result.candidates == ()


def test_no_instances_is_unavailable():
    catalog, tool_ref, integration_ref = setup_catalog()

    result = resolve_integration_selection(
        catalog, [], tool=tool_ref, integration=integration_ref
    )

    assert result.status == "unavailable"


def test_selection_must_be_a_declared_tool_dependency():
    declared = ComponentRef("provider.plugin", "search")
    unrelated = ComponentRef("provider.plugin", "other")
    tool_ref = ComponentRef("consumer.plugin", "web_search")
    catalog = resolve_components(
        SimpleNamespace(plugins=(
            plugin("provider.plugin", [integration("search"), integration("other")]),
            plugin("consumer.plugin", [tool("web_search", declared)]),
        )),
        enabled_components=[declared, unrelated, tool_ref],
    )

    with pytest.raises(IntegrationError, match="declared dependency"):
        resolve_integration_selection(
            catalog, [], tool=tool_ref, integration=unrelated
        )


def test_instances_must_match_installed_enabled_integration_component():
    catalog, _, integration_ref = setup_catalog()

    with pytest.raises(IntegrationError, match="does not match"):
        validate_integration_instances(
            catalog,
            [instance(integration_ref, "wrong-type", integration_type="http.api")],
        )


def test_duplicate_instance_references_are_rejected():
    catalog, _, integration_ref = setup_catalog()
    duplicate = instance(integration_ref, "same")

    with pytest.raises(IntegrationError, match="duplicate"):
        validate_integration_instances(catalog, [duplicate, duplicate])


def test_tool_not_ready_blocks_selection_even_if_instance_exists():
    catalog, tool_ref, integration_ref = setup_catalog()
    # Rebuild with the Tool disabled while leaving the Integration ready.
    snapshot = SimpleNamespace(plugins=(
        plugin("provider.plugin", [integration("search")]),
        plugin("consumer.plugin", [tool("web_search", integration_ref)]),
    ))
    catalog = resolve_components(snapshot, enabled_components=[integration_ref])

    result = resolve_integration_selection(
        catalog, [instance(integration_ref, "primary")],
        tool=tool_ref, integration=integration_ref,
    )

    assert result.status == "blocked"
    assert result.error == "tool_disabled"


def test_shared_usage_is_reference_counted_and_blocks_removal_until_released():
    catalog, _, integration_ref = setup_catalog()
    selected = instance(integration_ref, "shared").ref
    tracker = IntegrationUsageTracker()

    tracker.acquire(selected)
    tracker.acquire(selected)
    assert tracker.usage_count(selected) == 2
    with pytest.raises(IntegrationInUseError, match="2 active operation"):
        tracker.ensure_removable(selected)

    tracker.release(selected)
    assert tracker.usage_count(selected) == 1
    with pytest.raises(IntegrationInUseError):
        tracker.ensure_removable(selected)

    tracker.release(selected)
    assert tracker.usage_count(selected) == 0
    tracker.ensure_removable(selected)


def test_releasing_an_unheld_instance_is_rejected():
    ref = IntegrationInstanceRef(ComponentRef("provider.plugin", "search"), "primary")
    with pytest.raises(IntegrationError, match="no active usage"):
        IntegrationUsageTracker().release(ref)


def test_blocked_enabled_integration_keeps_saved_selection_visible_but_not_executable():
    integration_ref = ComponentRef("provider.plugin", "search")
    tool_ref = ComponentRef("consumer.plugin", "web_search")
    service_ref = ComponentRef("provider.plugin", "engine")
    integration_component = integration("search")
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
            plugin("consumer.plugin", [tool("web_search", integration_ref)]),
        )),
        enabled_components=[integration_ref, tool_ref, service_ref],
    )
    saved = instance(integration_ref, "default")

    with pytest.raises(IntegrationError):
        validate_integration_instances(catalog, [saved])
    assert validate_integration_instances(
        catalog, [saved], require_ready=False
    ) == (saved,)

    result = resolve_integration_selection(
        catalog, [saved], tool=tool_ref, integration=integration_ref,
        global_selection=saved.ref,
    )

    assert result.status == "blocked"
    assert result.error == "tool_not_ready"
    assert result.selected == saved.ref
    assert result.source == "global"
    assert result.candidates == (saved.ref,)
