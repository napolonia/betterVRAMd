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
