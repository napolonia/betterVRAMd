from __future__ import annotations

import sys

import pytest

from vramd.plugins.integration_process import spawn_bubblewrap_integration
from vramd.plugins.mcp_stdio import MCPStdioClient, MCPStdioError


def _server_source(*, malformed_response=False, paginated=False):
    return """
import json
import sys

for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    if method == "notifications/initialized":
        continue
    if method == "exit":
        break
    if "id" not in message:
        continue
    request_id = message["id"]
    if method == "initialize":
        result = {
            "protocolVersion": "2025-03-26",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "fixture-search", "version": "1.0.0"},
        }
    elif method == "tools/list":
        first_tool = {
            "name": "web_search",
            "description": "Search the web",
            "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}},
        }
        if PAGINATED and not message["params"].get("cursor"):
            result = {"tools": [first_tool], "nextCursor": "page-2"}
        elif PAGINATED:
            result = {"tools": [{"name": "web_fetch", "description": "Fetch a page", "inputSchema": {"type": "object"}}]}
        else:
            result = {"tools": [first_tool]}
    elif method == "tools/call":
        result = {"content": [{"type": "text", "text": "result for " + message["params"]["arguments"]["query"]}]}
    else:
        result = {}
    response_id = request_id + 1 if MALFORMED else request_id
    print(json.dumps({"jsonrpc": "2.0", "id": response_id, "result": result}), flush=True)
""".replace("MALFORMED", repr(malformed_response)).replace("PAGINATED", repr(paginated))


def test_mcp_stdio_client_initializes_lists_and_calls_tools():
    process = spawn_bubblewrap_integration(
        (sys.executable, "-u", "-c", _server_source())
    )
    try:
        client = MCPStdioClient(process)
        initialized = client.initialize()
        assert initialized["serverInfo"]["name"] == "fixture-search"
        assert client.initialized is True

        tools = client.list_tools()
        assert tools[0]["name"] == "web_search"

        result = client.call_tool("web_search", {"query": "local search"})
        assert result["content"][0]["text"] == "result for local search"
    finally:
        if process.poll() is None:
            process.terminate()
        process.close()


def test_mcp_stdio_client_requires_initialization_before_tool_requests():
    process = spawn_bubblewrap_integration(
        (sys.executable, "-u", "-c", "import time; time.sleep(60)")
    )
    try:
        client = MCPStdioClient(process)
        with pytest.raises(MCPStdioError, match="must initialize"):
            client.list_tools()
        with pytest.raises(MCPStdioError, match="must initialize"):
            client.call_tool("web_search", {"query": "test"})
    finally:
        if process.poll() is None:
            process.terminate()
        process.close()


def test_mcp_stdio_client_rejects_unexpected_response_ids():
    process = spawn_bubblewrap_integration(
        (sys.executable, "-u", "-c", _server_source(malformed_response=True))
    )
    try:
        client = MCPStdioClient(process)
        with pytest.raises(MCPStdioError, match="unexpected request id"):
            client.initialize()
    finally:
        if process.poll() is None:
            process.terminate()
        process.close()


def test_mcp_stdio_client_rejects_invalid_tool_arguments_before_writing():
    process = spawn_bubblewrap_integration(
        (sys.executable, "-u", "-c", _server_source())
    )
    try:
        client = MCPStdioClient(process)
        client.initialize()
        with pytest.raises(ValueError, match="name"):
            client.call_tool("", {})
        with pytest.raises(TypeError, match="object"):
            client.call_tool("web_search", [])
    finally:
        if process.poll() is None:
            process.terminate()
        process.close()



def test_mcp_stdio_client_follows_tools_list_pagination():
    process = spawn_bubblewrap_integration(
        (sys.executable, "-u", "-c", _server_source(paginated=True))
    )
    try:
        client = MCPStdioClient(process)
        client.initialize()
        tools = client.list_tools()
        assert [item["name"] for item in tools] == ["web_search", "web_fetch"]
    finally:
        if process.poll() is None:
            process.terminate()
        process.close()


def test_mcp_stdio_client_sends_exit_notification():
    process = spawn_bubblewrap_integration(
        (sys.executable, "-u", "-c", _server_source())
    )
    client = MCPStdioClient(process)
    client.initialize()
    client.close()
    assert process.wait(timeout=2) == 0
    assert client.initialized is False
    with pytest.raises(MCPStdioError, match="closed"):
        client.list_tools()
    client.close()
    process.close()


def test_mcp_cancel_request_is_written_while_tools_call_is_waiting():
    source = """
import json
import sys
import time
for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    if method == "notifications/initialized":
        continue
    if method == "exit":
        break
    if method == "initialize":
        result = {"protocolVersion": "2025-03-26", "capabilities": {"tools": {}},
                  "serverInfo": {"name": "cancel-fixture", "version": "1"}}
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), flush=True)
    elif method == "tools/call":
        time.sleep(0.35)
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"],
                          "result": {"content": []}}), flush=True)
    elif method == "notifications/cancelled":
        sys.stderr.write(json.dumps(message) + "\\n"); sys.stderr.flush()
"""
    import threading
    import time

    process = spawn_bubblewrap_integration(
        (sys.executable, "-u", "-c", source)
    )
    try:
        client = MCPStdioClient(process)
        client.initialize()
        result = []
        started = []
        operation_id = "a" * 32
        thread = threading.Thread(
            target=lambda: result.append(
                client.call_tool(
                    "web_search", {"query": "slow"}, operation_id=operation_id,
                    on_started=lambda: started.append(client.active_request_id),
                )
            )
        )
        thread.start()
        deadline = time.monotonic() + 2
        while not started and time.monotonic() < deadline:
            time.sleep(0.005)
        assert started == [2]
        request_id = client.cancel_request(operation_id)
        thread.join(timeout=2)
        assert not thread.is_alive()
        assert result == [{"content": []}]
        assert request_id == 2
        deadline = time.monotonic() + 2
        diagnostics = ""
        while "notifications/cancelled" not in diagnostics and time.monotonic() < deadline:
            diagnostics = process.diagnostics()
            time.sleep(0.005)
        assert '"method": "notifications/cancelled"' in diagnostics
        assert '"requestId": 2' in diagnostics
    finally:
        if process.poll() is None:
            process.terminate()
        process.close()


def test_mcp_server_cancellation_error_is_distinguished():
    from vramd.plugins.mcp_stdio import MCPRequestCancelledError

    source = """
import json
import sys
for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    if method == "notifications/initialized":
        continue
    if method == "exit":
        break
    if method == "initialize":
        result = {"protocolVersion": "2025-03-26", "capabilities": {"tools": {}},
                  "serverInfo": {"name": "cancel-fixture", "version": "1"}}
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), flush=True)
    elif method == "tools/call":
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"],
                          "error": {"code": -32800, "message": "Request cancelled"}}), flush=True)
"""
    process = spawn_bubblewrap_integration((sys.executable, "-u", "-c", source))
    try:
        client = MCPStdioClient(process)
        client.initialize()
        with pytest.raises(MCPRequestCancelledError, match="cancelled"):
            client.call_tool(
                "web_search", {"query": "cancel"}, operation_id="d" * 32
            )
    finally:
        if process.poll() is None:
            process.terminate()
        process.close()
