from __future__ import annotations

import sys
import threading

from vramd.plugins.integration_connections import (
    IntegrationConnectionError,
    IntegrationConnectionManager,
)
from vramd.plugins.integration_process import IntegrationProcess, spawn_bubblewrap_integration
from vramd.plugins.components import ComponentRef
from vramd.plugins.integrations import IntegrationInstanceRef, IntegrationUsageTracker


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
        query = message["params"]["arguments"]["query"]
        if query == "__protocol_error__":
            print(json.dumps({"jsonrpc": "2.0", "id": message["id"],
                              "error": {"code": -32001, "message": "search backend unavailable"}}),
                  flush=True)
            continue
        result = {"content": [{"type": "text", "text": query}]}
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

def test_integration_connection_preserves_mcp_protocol_error_details():
    processes: list[IntegrationProcess] = []

    def start(_plugin_id: str, _component_id: str) -> IntegrationProcess:
        process = spawn_bubblewrap_integration(
            (sys.executable, "-u", "-c", _SERVER)
        )
        processes.append(process)
        return process

    def stop(_plugin_id: str, _component_id: str) -> None:
        process = processes[-1]
        if process.poll() is None:
            process.wait(timeout=2)
        process.close()

    manager = IntegrationConnectionManager(start_process=start, stop_process=stop)
    try:
        try:
            manager.call_tool(
                "web.search", "searxng-mcp", "web_search",
                {"query": "__protocol_error__"},
            )
        except IntegrationConnectionError as exc:
            assert "search backend unavailable" in str(exc)
            assert "-32001" in str(exc)
        else:
            raise AssertionError("MCP protocol failure should reach the caller")
    finally:
        manager.stop("web.search", "searxng-mcp")


def test_connection_stop_waits_for_an_in_flight_mcp_call():
    processes: list[IntegrationProcess] = []

    def start(_plugin_id: str, _component_id: str) -> IntegrationProcess:
        process = spawn_bubblewrap_integration(
            (sys.executable, "-u", "-c", _SERVER)
        )
        processes.append(process)
        return process

    def stop(_plugin_id: str, _component_id: str) -> None:
        process = processes[-1]
        if process.poll() is None:
            process.wait()
        process.close()

    manager = IntegrationConnectionManager(start_process=start, stop_process=stop)
    connection = manager.connect("web.search", "searxng-mcp")
    call_entered = threading.Event()
    release_call = threading.Event()
    close_entered = threading.Event()
    stop_finished = threading.Event()
    call_results = {}

    def blocked_call(_name, _arguments):
        call_entered.set()
        release_call.wait()
        return {"content": [{"type": "text", "text": "completed"}]}

    connection.client.call_tool = blocked_call
    original_close = connection.close

    def observed_close():
        close_entered.set()
        original_close()

    connection.close = observed_close

    call_thread = threading.Thread(
        target=lambda: call_results.setdefault(
            "result",
            manager.call_tool(
                "web.search", "searxng-mcp", "web_search", {"query": "slow"}
            ),
        )
    )
    call_thread.start()
    call_entered.wait()

    def stop_connection():
        manager.stop("web.search", "searxng-mcp")
        stop_finished.set()

    stop_thread = threading.Thread(target=stop_connection)
    stop_thread.start()
    close_entered.wait()
    assert not stop_finished.is_set()

    release_call.set()
    call_thread.join()
    stop_thread.join()

    assert call_results["result"]["content"][0]["text"] == "completed"
    assert stop_finished.is_set()
    assert processes[0].poll() == 0


def test_connection_manager_refuses_stop_while_instance_lease_is_active():
    processes: list[IntegrationProcess] = []

    def start(_plugin_id: str, _component_id: str) -> IntegrationProcess:
        process = spawn_bubblewrap_integration(
            (sys.executable, "-u", "-c", _SERVER)
        )
        processes.append(process)
        return process

    def stop(_plugin_id: str, _component_id: str) -> None:
        process = processes[-1]
        if process.poll() is None:
            process.wait()
        process.close()

    tracker = IntegrationUsageTracker()
    instance_ref = IntegrationInstanceRef(
        ComponentRef("web.search", "searxng-mcp"), "secondary"
    )
    manager = IntegrationConnectionManager(
        start_process=start,
        stop_process=stop,
        usage_tracker=tracker,
    )
    manager.connect(
        "web.search", "searxng-mcp", instance_ref=instance_ref
    )
    tracker.acquire(instance_ref)

    try:
        try:
            manager.stop("web.search", "searxng-mcp")
        except IntegrationConnectionError as exc:
            assert "while an operation is using" in str(exc)
        else:
            raise AssertionError("Connection stop must be blocked by an active instance lease")
        assert processes[0].poll() is None
    finally:
        tracker.release(instance_ref)

    manager.stop("web.search", "searxng-mcp")
    assert processes[0].poll() == 0
