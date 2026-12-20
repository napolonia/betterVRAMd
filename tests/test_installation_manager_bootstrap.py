from __future__ import annotations

from vramd.plugins.installation_manager_api import bootstrap_registered_provider_graph
from vramd.plugins.installation_manager_state import InstallationManagerStateStore


def test_bootstrap_preserves_existing_committed_consumer_binding(tmp_path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    timestamp = "2026-12-20T00:00:00+00:00"
    provider = {
        "installation_id": "prv_existing_integration",
        "provider_id": "example.search-integration",
        "provider_version": "1.2.3",
        "kind": "integration",
        "scope": "package",
        "coexistence": "side-by-side",
        "instances": {"cardinality": "single", "sharing": "shared"},
        "provisioning": {"strategy": "package-payload"},
        "location_id": "packages/sample.plugin",
        "source": {
            "source_type": "package-payload",
            "canonical_source": None,
            "artifact": "sample.plugin",
            "sha256": None,
            "lock_reference": None,
        },
        "verification_status": "verified",
        "lifecycle_state": "installed",
        "created_at": timestamp,
        "updated_at": timestamp,
    }
    edge = {
        "edge_id": "edg_existing_binding",
        "consumer": {
            "plugin_id": "sample.plugin",
            "component_id": "tool",
            "instance_id": None,
        },
        "requirement_id": "integration",
        "provider_id": "example.search-integration",
        "provider_installation_id": "prv_existing_integration",
        "resource_id": None,
        "state": "committed",
    }
    store.replace_state({
        "schema_version": 1,
        "providers": [provider],
        "consumers": [edge],
        "resources": [],
        "user_intents": [],
        "operations": [],
    })
    manifest = {
        "components": [
            {
                "id": "tool",
                "requires": [{
                    "id": "integration",
                    "provider": "example.search-integration",
                    "version": ">=1.0.0",
                    "kind": "integration",
                    "scopes": ["package"],
                    "selection": "reuse-compatible",
                }],
                "provides": [],
            },
            {
                "id": "integration",
                "requires": [],
                "provides": [{
                    "id": "example.search-integration",
                    "version": "1.2.3",
                    "kind": "integration",
                    "scope": "package",
                    "coexistence": "side-by-side",
                    "instances": {"cardinality": "single", "sharing": "shared"},
                    "provisioning": {"strategy": "package-payload"},
                }],
            },
        ],
    }
    before = store.read_state()

    result = bootstrap_registered_provider_graph(
        installed_manifests=[("sample.plugin", manifest, "installed")],
        store=store,
    )

    after = store.read_state()
    assert result["created_consumer_edge_ids"] == []
    assert after["providers"] == before["providers"]
    assert after["consumers"] == before["consumers"]
