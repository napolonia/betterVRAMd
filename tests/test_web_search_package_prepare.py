from __future__ import annotations

import importlib.util
import io
from pathlib import Path
import tarfile

from vramd.plugins.validation import validate_manifest


_PREPARE_PATH = (
    Path(__file__).resolve().parents[1]
    / "packages"
    / "web-search"
    / "prepare.py"
)
_SPEC = importlib.util.spec_from_file_location("web_search_prepare", _PREPARE_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_PREPARE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_PREPARE)


def test_web_search_manifest_declares_tool_integration_and_engine_dependency():
    manifest = validate_manifest(_PREPARE._manifest([]))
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


def test_web_search_manifest_shares_wheel_inventory_across_component_runtimes():
    wheels = [{"path": "wheels/example-1.0-py3-none-any.whl", "sha256": "a" * 64}]
    manifest = _PREPARE._manifest(wheels)

    assert manifest["components"][1]["runtime"]["wheels"] == wheels
    assert manifest["components"][2]["runtime"]["wheels"] == wheels


def test_source_archive_copy_extracts_only_the_requested_package_tree(tmp_path):
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w:gz") as archive:
        for name, value in (
            ("upstream-abc/searx/__init__.py", b"engine"),
            ("upstream-abc/other/ignored.py", b"ignore"),
        ):
            info = tarfile.TarInfo(name)
            info.size = len(value)
            archive.addfile(info, io.BytesIO(value))

    destination = tmp_path / "engine"
    _PREPARE._copy_archive_tree(payload.getvalue(), "searx", destination)

    assert (destination / "__init__.py").read_bytes() == b"engine"
    assert not (tmp_path / "other").exists()


def test_source_archive_copy_rejects_traversal(tmp_path):
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w:gz") as archive:
        info = tarfile.TarInfo("upstream-abc/searx/../../outside.py")
        info.size = 1
        archive.addfile(info, io.BytesIO(b"x"))

    try:
        _PREPARE._copy_archive_tree(payload.getvalue(), "searx", tmp_path / "engine")
    except _PREPARE.PreparationError:
        pass
    else:
        raise AssertionError("unsafe source archive path was accepted")
