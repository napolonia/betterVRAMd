from __future__ import annotations

import sys

import pytest

from vramd.plugins.integration_process import spawn_bubblewrap_integration
from vramd.plugins.mcp_stdio import MCPStdioClient, MCPStdioError


def _server_source(*, malformed_response=False):
    return """
import json
import sys

for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    if method == "notifications/initialized":
        continue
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
        result = {"tools": [{
            "name": "web_search",
            "description": "Search the web",
            "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}},
        }]}
    elif method == "tools/call":
        result = {"content": [{"type": "text", "text": "result for " + message["params"]["arguments"]["query"]}]}
    else:
        result = {}
    response_id = request_id + 1 if MALFORMED else request_id
    print(json.dumps({"jsonrpc": "2.0", "id": response_id, "result": result}), flush=True)
""".replace("MALFORMED", repr(malformed_response))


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
