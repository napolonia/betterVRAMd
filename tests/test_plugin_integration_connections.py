from __future__ import annotations

import sys

from vramd.plugins.integration_connections import IntegrationConnectionManager
from vramd.plugins.integration_process import IntegrationProcess, spawn_bubblewrap_integration


_SERVER = """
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
    if method == "initialize":
        result = {"protocolVersion": "2025-03-26", "capabilities": {"tools": {}},
                  "serverInfo": {"name": "connection-fixture", "version": "1"}}
    elif method == "tools/list":
        result = {"tools": [{"name": "web_search", "inputSchema": {"type": "object"}}]}
    elif method == "tools/call":
        result = {"content": [{"type": "text", "text": message["params"]["arguments"]["query"]}]}
    elif method == "shutdown":
        result = {}
    else:
        result = {}
    print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), flush=True)
"""


def test_integration_connection_manager_connects_reuses_invokes_and_stops():
    processes: list[IntegrationProcess] = []
    starts: list[tuple[str, str]] = []
    stops: list[tuple[str, str]] = []

    def start(plugin_id: str, component_id: str) -> IntegrationProcess:
        starts.append((plugin_id, component_id))
        process = spawn_bubblewrap_integration(
            (sys.executable, "-u", "-c", _SERVER)
        )
        processes.append(process)
        return process

    def stop(plugin_id: str, component_id: str) -> None:
        stops.append((plugin_id, component_id))
        process = processes[-1]
        if process.poll() is None:
            process.wait(timeout=2)
        process.close()

    manager = IntegrationConnectionManager(start_process=start, stop_process=stop)
    result = manager.call_tool("web.search", "searxng-mcp", "web_search", {"query": "hello"})
    assert result["content"][0]["text"] == "hello"

    connection = manager.connect("web.search", "searxng-mcp")
    assert connection.tools[0]["name"] == "web_search"
    assert starts == [("web.search", "searxng-mcp")]

    manager.stop("web.search", "searxng-mcp")
    assert stops == [("web.search", "searxng-mcp")]
    assert processes[0].poll() == 0
