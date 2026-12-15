from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

from io import BytesIO\nimport zipfile\n\nfrom vramd.plugins.manifest import parse_manifest\nfrom vramd.plugins.package import inspect_package


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "examples" / "mock_test_tool"
PLUGIN = FIXTURE / "plugin.py"


def test_mock_test_tool_manifest_declares_only_local_test_actions():
    manifest = parse_manifest((FIXTURE / "manifest.json").read_text(encoding="utf-8"))

    assert manifest["plugin"]["id"] == "mock-test-tool"
    assert manifest["runtime"] == {"kind": "python", "entrypoint": "plugin.py"}
    component = manifest["components"][0]
    assert component["id"] == "test_tool"
    assert [action["id"] for action in component["actions"]] == [
        "echo", "controlled_failure"
    ]
    assert all(action["permissions"] for action in component["actions"])
    assert all(not component.get("dependencies") for component in manifest["components"])


def test_mock_test_tool_serves_echo_and_controlled_failure_over_json_rpc():
    requests = [
        {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "1", "pluginId": "mock-test-tool"},
        },
        {"jsonrpc": "2.0", "method": "initialized", "params": {}},
        {
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {
                "componentId": "test_tool",
                "actionId": "echo",
                "arguments": {"message": "hello", "label": "slice-37"},
            },
        },
        {
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {
                "componentId": "test_tool",
                "actionId": "controlled_failure",
                "arguments": {"reason": "exercise failed activity"},
            },
        },
        {"jsonrpc": "2.0", "id": 4, "method": "shutdown", "params": {}},
    ]
    completed = subprocess.run(
        [sys.executable, "-I", str(PLUGIN)],
        input="".join(json.dumps(item) + "\n" for item in requests),
        text=True,
        capture_output=True,
        timeout=5,
        check=True,
    )
    responses = [json.loads(line) for line in completed.stdout.splitlines()]

    assert [item["id"] for item in responses] == [1, 2, 3, 4]
    assert responses[0]["result"] == {"protocolVersion": "1"}
    assert responses[1]["result"] == {
        "ok": True,
        "result": {
            "message": "hello",
            "label": "slice-37",
            "fixture": "mock-test-tool",
            "note": "This result was generated locally by the harmless test fixture.",
        },
    }
    assert responses[2]["result"] == {
        "ok": False,
        "error": {
            "code": "mock_test_failure",
            "message": "Controlled failure from mock-test-tool.",
        },
    }
    assert responses[3]["result"] == {}
    assert completed.stderr == ""


def test_mock_test_tool_package_passes_the_real_package_inspector():
    package = BytesIO()
    with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", (FIXTURE / "manifest.json").read_bytes())
        archive.writestr("plugin.py", PLUGIN.read_bytes())

    inspected = inspect_package(package)
    assert inspected.manifest["plugin"]["id"] == "mock-test-tool"
    assert {item.path for item in inspected.files} == {"manifest.json", "plugin.py"}
