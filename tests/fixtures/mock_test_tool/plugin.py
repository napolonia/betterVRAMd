"""Harmless JSON-RPC plugin used to exercise the betterVRAMd Tool pipeline.

The plugin intentionally has no network, filesystem, credential, or model
operations. stdout is reserved for newline-delimited JSON-RPC messages.
"""
from __future__ import annotations

import json
import sys
from typing import Any


def send(message: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def handle(method: str, params: dict[str, Any]) -> Any:
    if method == "initialize":
        if params.get("protocolVersion") != "1" or params.get("pluginId") != "mock-test-tool":
            raise ValueError("Unsupported initialization request.")
        return {"protocolVersion": "1"}

    if method == "tools/call":
        component_id = params.get("componentId")
        action_id = params.get("actionId")
        arguments = params.get("arguments")
        if component_id != "test_tool" or not isinstance(arguments, dict):
            return {
                "ok": False,
                "error": {"code": "invalid_test_call", "message": "Invalid mock test action."},
            }

        if action_id == "echo":
            return {
                "ok": True,
                "result": {
                    "message": arguments["message"],
                    "label": arguments.get("label"),
                    "fixture": "mock-test-tool",
                    "note": "This result was generated locally by the harmless test fixture.",
                },
            }

        if action_id == "controlled_failure":
            return {
                "ok": False,
                "error": {
                    "code": "mock_test_failure",
                    "message": "Controlled failure from mock-test-tool.",
                },
            }

        return {
            "ok": False,
            "error": {"code": "unknown_test_action", "message": "Unknown mock test action."},
        }

    if method == "shutdown":
        return {}

    raise ValueError("Unsupported RPC method.")


def main() -> int:
    for raw in sys.stdin:
        try:
            request = json.loads(raw)
            if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
                continue
            method = request.get("method")
            request_id = request.get("id")
            if not isinstance(method, str):
                continue
            if method == "initialized":
                continue
            try:
                result = handle(method, request.get("params") or {})
                if request_id is not None:
                    send({"jsonrpc": "2.0", "id": request_id, "result": result})
            except Exception:
                if request_id is not None:
                    send({
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "error": {"code": -32000, "message": "Mock test plugin request failed."},
                    })
            if method == "shutdown":
                return 0
        except (json.JSONDecodeError, TypeError):
            continue
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
