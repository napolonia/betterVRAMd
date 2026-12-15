#!/usr/bin/env python3
"""Start and enable mock-test-tool for one explicitly selected conversation."""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request


def post(base_url: str, path: str, payload: dict[str, object]) -> dict[str, object]:
    request = urllib.request.Request(
        base_url.rstrip("/") + path,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read(4096).decode("utf-8", errors="replace")
        raise RuntimeError(f"{path} failed (HTTP {exc.code}): {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Could not reach betterVRAMd API: {exc.reason}") from exc
    if not isinstance(result, dict):
        raise RuntimeError(f"{path} returned an unexpected response.")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--conversation-id", required=True, help="Exact saved conversation ID to activate the Tool in.")
    parser.add_argument(
        "--base-url",
        default=os.environ.get("BETTER_VRAMD_API_URL", "http://127.0.0.1:8765"),
        help="betterVRAMd API base URL (default: %(default)s)",
    )
    args = parser.parse_args()
    conversation_id = args.conversation_id.strip()
    if not conversation_id:
        parser.error("--conversation-id cannot be empty.")

    try:
        started = post(args.base_url, "/v1/plugins/mock-test-tool/start", {})
        global_state = post(args.base_url, "/v1/plugins/tools/availability", {
            "plugin_id": "mock-test-tool",
            "component_id": "test_tool",
            "enabled": True,
        })
        chat_state = post(args.base_url, "/v1/plugins/tools/availability", {
            "plugin_id": "mock-test-tool",
            "component_id": "test_tool",
            "conversation_id": conversation_id,
            "active": True,
        })
    except (OSError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    print("Mock Test Tool started and enabled.")
    print(f"Runtime: {started.get('data', {}).get('state', 'unknown')}")
    print(f"Global availability: {global_state.get('data', {}).get('global_enabled', 'unknown')}")
    print(f"Chat availability: {chat_state.get('data', {}).get('available', 'unknown')}")
    print(f"Conversation: {conversation_id}")
    print("The plugin is now available only in this selected chat, subject to normal action approval.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
