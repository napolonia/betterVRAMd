"""Contract checks for the real Web Search package manifest."""
from __future__ import annotations

import json
from pathlib import Path

from vramd.plugins.validation import validate_manifest


_PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "packages" / "web-search"


def _validated_source_manifest():
    authored = json.loads((_PACKAGE_ROOT / "manifest.json").read_text(encoding="utf-8"))
    # The package builder calculates this digest from the pinned archive URL.
    authored["components"][2]["provides"][0]["provisioning"]["archive"]["sha256"] = "a" * 64
    return validate_manifest(authored)


def test_web_search_manifest_declares_shared_tool_integration_service_and_runtimes():
    manifest = _validated_source_manifest()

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
    manifest = _validated_source_manifest()
    service = next(item for item in manifest["components"] if item["id"] == "searxng-engine")
    provider = next(item for item in service["provides"] if item["kind"] == "service")
    archive = provider["provisioning"]["archive"]

    assert archive["sha256"] == "a" * 64
    assert archive["revision"] == "d370bd309721f54f4548c93c13fc2161153c4634"
    assert archive["strip_prefix"] == (
        "searxng-d370bd309721f54f4548c93c13fc2161153c4634"
    )


def test_web_search_action_schema_constrains_optional_search_filters():
    manifest = _validated_source_manifest()
    tool = next(item for item in manifest["components"] if item["id"] == "web-search")
    schema = tool["actions"][0]["input_schema"]["properties"]

    assert schema["engines"]["items"]["enum"] == ["google", "bing", "duckduckgo"]
    assert schema["categories"]["items"]["enum"] == [
        "general", "images", "videos", "news", "map", "music",
        "it", "science", "files", "social media",
    ]
    assert schema["language"]["pattern"] == "^(all|auto|[a-z]{2}(-[A-Z]{2})?)$"


def test_web_search_package_has_no_package_authored_preparation_script():
    assert not (_PACKAGE_ROOT / "prepare.py").exists()
