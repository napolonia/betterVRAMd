from __future__ import annotations

import json
from pathlib import Path

from vramd.plugins.validation import validate_manifest


_PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "packages" / "web-search"


def _validated_source_manifest():
    manifest = json.loads((_PACKAGE_ROOT / "manifest.json").read_text(encoding="utf-8"))
    # The generic package builder fills this digest from the pinned archive URL.
    manifest["components"][2]["provides"][0]["provisioning"]["archive"]["sha256"] = "a" * 64
    return validate_manifest(manifest)


def test_web_search_manifest_declares_tool_integration_and_managed_engine():
    manifest = _validated_source_manifest()
    components = {item["id"]: item for item in manifest["components"]}

    assert components["web-search"]["type"] == "tool"
    assert components["web-search"]["dependencies"] == [{
        "plugin_id": "web.search",
        "component_id": "searxng-mcp",
    }]
    assert components["searxng-mcp"]["type"] == "integration"
    assert components["searxng-mcp"]["integration_type"] == "mcp.stdio"
    assert components["searxng-mcp"]["dependencies"] == [{
        "plugin_id": "web.search",
        "component_id": "searxng-engine",
    }]
    assert components["searxng-engine"]["type"] == "service"
    assert components["searxng-mcp"]["runtime"]["entrypoint"] == "integration.py"
    assert components["searxng-engine"]["runtime"]["entrypoint"] == "service.py"


def test_web_search_python_dependencies_are_toolbox_provider_requirements():
    manifest = _validated_source_manifest()
    components = {item["id"]: item for item in manifest["components"]}

    integration_provider = next(
        item for item in components["searxng-mcp"]["provides"]
        if item["kind"] == "python-runtime"
    )
    service_provider = next(
        item for item in components["searxng-engine"]["provides"]
        if item["kind"] == "python-runtime"
    )
    assert integration_provider["provisioning"]["strategy"] == "python-wheel-set"
    assert integration_provider["provisioning"]["requirements"] == "requirements-integration.txt"
    assert service_provider["provisioning"]["strategy"] == "python-wheel-set"
    assert service_provider["provisioning"]["requirements"] == "requirements-engine.txt"

    service = next(
        item for item in components["searxng-engine"]["provides"]
        if item["kind"] == "service"
    )
    assert service["provisioning"]["strategy"] == "managed-service-archive"
    assert len(service["provisioning"]["archive"]["sha256"]) == 64


def test_web_search_package_contains_only_authored_entrypoints_and_requirements_inputs():
    assert (_PACKAGE_ROOT / "integration.py").is_file()
    assert (_PACKAGE_ROOT / "service.py").is_file()
    assert (_PACKAGE_ROOT / "requirements-integration.txt").is_file()
    assert (_PACKAGE_ROOT / "requirements-engine.txt").is_file()
    assert not (_PACKAGE_ROOT / "prepare.py").exists()
