from __future__ import annotations

from types import SimpleNamespace

import pytest

from vramd.plugins.components import (
    ComponentCatalogError,
    ComponentRef,
    resolve_components,
)


def plugin(plugin_id, components, *, status="installed"):
    manifest = {
        "plugin": {"id": plugin_id, "name": plugin_id.title()},
        "components": components,
    }
    entry = SimpleNamespace(plugin_id=plugin_id)
    return SimpleNamespace(
        entry=entry,
        plugin_id=plugin_id,
        status=status,
        manifest=manifest if status == "installed" else None,
    )


def tool(component_id, dependencies=()):
    return {
        "id": component_id,
        "type": "tool",
        "name": component_id.title(),
        "description": "A test Tool",
        "dependencies": [
            {"plugin_id": ref.plugin_id, "component_id": ref.component_id}
            for ref in dependencies
        ],
        "actions": [],
    }


def integration(component_id, dependencies=()):
    return {
        "id": component_id,
        "type": "integration",
        "name": component_id.title(),
        "description": "A test Integration",
        "dependencies": [
            {"plugin_id": ref.plugin_id, "component_id": ref.component_id}
            for ref in dependencies
        ],
        "integration_type": "http.api",
    }


def discovery(*plugins):
    return SimpleNamespace(plugins=plugins)


def service(component_id, dependencies=()):
    return {
        "id": component_id,
        "type": "service",
        "name": component_id.title(),
        "description": "A package-managed local service",
        "dependencies": [
            {"plugin_id": ref.plugin_id, "component_id": ref.component_id}
            for ref in dependencies
        ],
        "runtime": {
            "kind": "python",
            "entrypoint": "service/main.py",
            "wheels": [],
        },
    }


def test_catalog_is_deterministic_and_components_default_to_disabled():
    snapshot = discovery(
        plugin("zeta.plugin", [tool("z_tool")]),
        plugin("alpha.plugin", [integration("provider"), tool("search")]),
    )

    result = resolve_components(snapshot)

    assert [(item.ref.plugin_id, item.ref.component_id) for item in result.components] == [
        ("alpha.plugin", "provider"),
        ("alpha.plugin", "search"),
        ("zeta.plugin", "z_tool"),
    ]
    assert {item.status for item in result.resolutions} == {"disabled"}
    assert result.get(ComponentRef("alpha.plugin", "provider")).component.component_type == "integration"


def test_enabled_component_without_dependencies_is_ready():
    ref = ComponentRef("sample.plugin", "standalone")
    result = resolve_components(
        discovery(plugin("sample.plugin", [tool("standalone")])),
        enabled_components=[ref],
    )

    assert result.get(ref).status == "ready"
    assert result.get(ref).enabled is True


def test_service_component_participates_in_dependency_readiness_without_becoming_an_integration():
    engine = ComponentRef("search.plugin", "engine")
    wrapper = ComponentRef("search.plugin", "wrapper")
    snapshot = discovery(plugin("search.plugin", [
        service("engine"),
        integration("wrapper", [engine]),
    ]))

    stopped = resolve_components(snapshot, enabled_components=[engine, wrapper])
    assert stopped.get(engine).status == "blocked"
    assert stopped.get(engine).error == "service_not_running"
    assert stopped.get(wrapper).status == "blocked"
    assert stopped.get(wrapper).blockers == (engine,)

    running = resolve_components(
        snapshot,
        enabled_components=[engine, wrapper],
        ready_services=[engine],
    )
    assert running.get(engine).status == "ready"
    assert running.get(engine).component.component_type == "service"
    assert running.get(engine).component.integration_type is None
    assert running.get(wrapper).status == "ready"


def test_cross_plugin_dependency_requires_both_components_enabled():
    provider = ComponentRef("provider.plugin", "search_api")
    consumer = ComponentRef("consumer.plugin", "web_search")
    snapshot = discovery(
        plugin("consumer.plugin", [tool("web_search", [provider])]),
        plugin("provider.plugin", [integration("search_api")]),
    )

    disabled_provider = resolve_components(snapshot, enabled_components=[consumer])
    assert disabled_provider.get(consumer).status == "blocked"
    assert disabled_provider.get(consumer).blockers == (provider,)

    enabled_both = resolve_components(snapshot, enabled_components=[consumer, provider])
    assert enabled_both.get(provider).status == "ready"
    assert enabled_both.get(consumer).status == "ready"


def test_missing_dependency_blocks_only_its_dependent_component():
    missing = ComponentRef("missing.plugin", "provider")
    dependent = ComponentRef("sample.plugin", "dependent")
    independent = ComponentRef("sample.plugin", "independent")
    result = resolve_components(
        discovery(plugin("sample.plugin", [
            tool("dependent", [missing]),
            tool("independent"),
        ])),
        enabled_components=[dependent, independent],
    )

    assert result.get(dependent).status == "blocked"
    assert result.get(dependent).blockers == (missing,)
    assert result.get(independent).status == "ready"


def test_broken_plugin_is_not_catalogued_and_acts_as_missing_dependency():
    dependency = ComponentRef("broken.plugin", "provider")
    dependent = ComponentRef("consumer.plugin", "consumer")
    result = resolve_components(
        discovery(
            plugin("broken.plugin", [integration("provider")], status="broken"),
            plugin("consumer.plugin", [tool("consumer", [dependency])]),
        ),
        enabled_components=[dependent],
    )

    assert len(result.components) == 1
    assert result.get(dependent).status == "blocked"
    assert result.get(dependent).blockers == (dependency,)


def test_bidirectional_dependency_cycle_blocks_cycle_members():
    first = ComponentRef("first.plugin", "tool")
    second = ComponentRef("second.plugin", "integration")
    result = resolve_components(
        discovery(
            plugin("first.plugin", [tool("tool", [second])]),
            plugin("second.plugin", [integration("integration", [first])]),
        ),
        enabled_components=[first, second],
    )

    assert result.get(first).status == "blocked"
    assert result.get(first).error == "dependency_cycle"
    assert result.get(second).status == "blocked"
    assert result.get(second).error == "dependency_cycle"


def test_dependant_of_cycle_is_blocked_by_cycle_dependency():
    first = ComponentRef("first.plugin", "first")
    second = ComponentRef("second.plugin", "second")
    third = ComponentRef("third.plugin", "third")
    result = resolve_components(
        discovery(
            plugin("first.plugin", [tool("first", [second])]),
            plugin("second.plugin", [tool("second", [first])]),
            plugin("third.plugin", [tool("third", [first])]),
        ),
        enabled_components=[first, second, third],
    )

    assert result.get(first).error == "dependency_cycle"
    assert result.get(second).error == "dependency_cycle"
    assert result.get(third).status == "blocked"
    assert result.get(third).blockers == (first,)


def test_disabled_service_cannot_be_marked_runtime_ready():
    ref = ComponentRef("sample.plugin", "engine")
    with pytest.raises(ComponentCatalogError, match="Disabled Service"):
        resolve_components(
            discovery(plugin("sample.plugin", [service("engine")])),
            ready_services=[ref],
        )


def test_only_known_service_components_can_be_marked_runtime_ready():
    ref = ComponentRef("sample.plugin", "tool")
    with pytest.raises(ComponentCatalogError, match="Only Service"):
        resolve_components(
            discovery(plugin("sample.plugin", [tool("tool")])),
            enabled_components=[ref],
            ready_services=[ref],
        )


def test_unknown_or_unavailable_component_cannot_be_enabled():
    with pytest.raises(ComponentCatalogError, match="unknown or unavailable"):
        resolve_components(
            discovery(plugin("sample.plugin", [tool("known")])),
            enabled_components=[ComponentRef("other.plugin", "unknown")],
        )


def test_invalid_enablement_input_is_rejected():
    with pytest.raises(ComponentCatalogError, match="ComponentRef"):
        resolve_components(discovery(), enabled_components=["sample.plugin/tool"])


def test_long_dependency_chain_does_not_depend_on_python_recursion_limit():
    components = []
    enabled = []
    previous = None
    for index in range(1200):
        plugin_id = f"p{index:04d}.plugin"
        component_id = "component"
        ref = ComponentRef(plugin_id, component_id)
        dependencies = [previous] if previous is not None else []
        components.append(plugin(plugin_id, [tool(component_id, dependencies)]))
        enabled.append(ref)
        previous = ref

    result = resolve_components(discovery(*components), enabled_components=enabled)

    assert len(result.components) == 1200
    assert result.get(previous).status == "ready"
