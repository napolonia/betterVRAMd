"""Contract checks for the real Web Search package manifest."""
from __future__ import annotations

import runpy

from vramd.plugins.validation import validate_manifest


def test_web_search_manifest_declares_shared_tool_integration_service_and_runtimes():
    authored = runpy.run_path("packages/web-search/prepare.py")["_manifest"]()
    manifest = validate_manifest(authored)

    assert manifest["manifest_version"] == 2
    components = {item["id"]: item for item in manifest["components"]}
    tool = components["web-search"]
    integration = components["searxng-mcp"]
    service = components["searxng-engine"]

    assert tool["requires"][0]["kind"] == "integration"
    assert tool["requires"][0]["provider"] == integration["provides"][0]["id"]
    assert integration["requires"][0]["kind"] == "service"
    assert integration["requires"][0]["provider"] == service["provides"][0]["id"]

    python_providers = {
        provider["provisioning"]["lockfile"]
        for component in (integration, service)
        for provider in component["provides"]
        if provider["kind"] == "python-runtime"
    }
    assert python_providers == {
        "locks/searxng-engine.json",
        "locks/searxng-mcp.json",
    }
    assert all(
        provider["provisioning"]["strategy"] == "python-wheel-set"
        for component in (integration, service)
        for provider in component["provides"]
        if provider["kind"] == "python-runtime"
    )



def test_manifest_accepts_hash_pinned_managed_service_source_archive():
    authored = runpy.run_path("packages/web-search/prepare.py")["_manifest"]()
    service = next(item for item in authored["components"] if item["id"] == "searxng-engine")
    provider = next(item for item in service["provides"] if item["kind"] == "service")
    provider["provisioning"] = {
        "strategy": "managed-service-archive",
        "archive": {
            "url": "https://codeload.github.com/searxng/searxng/tar.gz/d370bd309721f54f4548c93c13fc2161153c4634",
            "sha256": "a" * 64,
            "revision": "d370bd309721f54f4548c93c13fc2161153c4634",
            "strip_prefix": "searxng-d370bd309721f54f4548c93c13fc2161153c4634/searx",
        },
    }

    manifest = validate_manifest(authored)
    normalized_service = next(
        item for item in manifest["components"] if item["id"] == "searxng-engine"
    )
    normalized_provider = next(
        item for item in normalized_service["provides"] if item["kind"] == "service"
    )
    assert normalized_provider["provisioning"] == provider["provisioning"]
