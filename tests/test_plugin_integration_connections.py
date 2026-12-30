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

    def start(plugin_id: str, component_id: str, instance_ref, config, fingerprint) -> IntegrationProcess:
        starts.append((plugin_id, component_id))
        process = spawn_bubblewrap_integration(
            (sys.executable, "-u", "-c", _SERVER)
        )
        processes.append(process)
        return process

    def stop(plugin_id: str, component_id: str, instance_ref, fingerprint) -> None:
        stops.append((plugin_id, component_id))
        process = processes[-1]
        if process.poll() is None:
            process.wait(timeout=2)
        process.close()

    manager = IntegrationConnectionManager(start_process=start, stop_process=stop)
    connection, created = manager.connect_with_status("web.search", "searxng-mcp")
    assert connection.tools[0]["name"] == "web_search"
    assert created is True

    result = manager.call_tool("web.search", "searxng-mcp", "web_search", {"query": "hello"})
    assert result["content"][0]["text"] == "hello"

    reused, created = manager.connect_with_status("web.search", "searxng-mcp")
    assert reused is connection
    assert created is False
    assert manager.is_connected("web.search", "searxng-mcp") is True
    assert manager.is_connected(
        "web.search", "searxng-mcp", config={"different": True}
    ) is False
    assert starts == [("web.search", "searxng-mcp")]

    manager.stop("web.search", "searxng-mcp")
    assert manager.is_connected("web.search", "searxng-mcp") is False
    assert stops == [("web.search", "searxng-mcp")]
    assert processes[0].poll() == 0

def test_integration_connection_preserves_mcp_protocol_error_details():
    processes: list[IntegrationProcess] = []

    def start(_plugin_id: str, _component_id: str, _instance_ref, _config, _fingerprint) -> IntegrationProcess:
        process = spawn_bubblewrap_integration(
            (sys.executable, "-u", "-c", _SERVER)
        )
        processes.append(process)
        return process

    def stop(_plugin_id: str, _component_id: str, _instance_ref, _fingerprint) -> None:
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

    def start(_plugin_id: str, _component_id: str, _instance_ref, _config, _fingerprint) -> IntegrationProcess:
        process = spawn_bubblewrap_integration(
            (sys.executable, "-u", "-c", _SERVER)
        )
        processes.append(process)
        return process

    def stop(_plugin_id: str, _component_id: str, _instance_ref, _fingerprint) -> None:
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


def test_force_quit_targets_only_the_active_operation_and_reaps_process():
    processes = []
    force_calls = []

    def start(_plugin_id, _component_id, _instance_ref, _config, _fingerprint):
        process = spawn_bubblewrap_integration((sys.executable, "-u", "-c", _SERVER))
        processes.append(process)
        return process

    def stop(_plugin_id, _component_id, _instance_ref, _fingerprint):
        process = processes[-1]
        if process.poll() is None:
            process.wait(timeout=2)
        process.close()

    def force(_plugin_id, _component_id, _instance_ref, _fingerprint):
        force_calls.append(True)
        process = processes[-1]
        if process.poll() is None:
            process.kill()
        process.wait(timeout=2)
        process.close()

    manager = IntegrationConnectionManager(
        start_process=start, stop_process=stop, force_quit_process=force
    )
    connection = manager.connect("web.search", "searxng-mcp")
    operation_id = "e" * 32
    with manager._active_operations_lock:
        manager._active_operations[operation_id] = connection
    connection._active_operation_id = operation_id

    assert manager.force_quit_tool(operation_id) in (0, -9)
    assert force_calls == [True]
    assert processes[0].poll() is not None
    assert connection._closed is True
    assert manager._connections == {}
    manager.stop("web.search", "searxng-mcp")


def test_force_quit_can_escalate_while_component_stop_waits_for_active_call():
    import time

    processes = []
    stop_calls = []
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
                  "serverInfo": {"name": "blocking-fixture", "version": "1"}}
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), flush=True)
    elif method == "tools/call":
        time.sleep(30)
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": {"content": []}}), flush=True)
"""
    def start(_plugin_id, _component_id, _instance_ref, _config, _fingerprint):
        process = spawn_bubblewrap_integration((sys.executable, "-u", "-c", source))
        processes.append(process)
        return process

    def stop(_plugin_id, _component_id, _instance_ref, _fingerprint):
        stop_calls.append(True)
        process = processes[-1]
        if process.poll() is None:
            process.wait(timeout=2)
        process.close()

    def force(_plugin_id, _component_id, _instance_ref, _fingerprint):
        # This test isolates manager/connection lock ordering. Process reaping
        # is the contract under test here; stream/guard-thread cleanup is
        # covered by the managed-process lifecycle tests.
        process = processes[-1]
        if process.poll() is None:
            process.kill()
        process.wait(timeout=2)

    manager = IntegrationConnectionManager(
        start_process=start, stop_process=stop, force_quit_process=force
    )
    connection = manager.connect("web.search", "searxng-mcp")
    operation_id = "9" * 32
    started = threading.Event()
    close_entered = threading.Event()
    stop_finished = threading.Event()
    call_errors = []
    original_close = connection.close

    def observed_close():
        close_entered.set()
        original_close()

    connection.close = observed_close

    def call():
        try:
            manager.call_tool(
                "web.search", "searxng-mcp", "web_search", {"query": "slow"},
                operation_id=operation_id,
                on_started=started.set,
            )
        except Exception as exc:
            call_errors.append(exc)

    call_thread = threading.Thread(target=call)
    call_thread.start()
    assert started.wait(timeout=2)

    def stop_component():
        manager.stop("web.search", "searxng-mcp")
        stop_finished.set()

    stop_thread = threading.Thread(target=stop_component)
    stop_thread.start()
    assert close_entered.wait(timeout=2)
    assert not stop_finished.is_set()

    force_results = []
    force_errors = []

    def force_operation():
        try:
            force_results.append(manager.force_quit_tool(operation_id))
        except Exception as exc:
            force_errors.append(exc)

    force_thread = threading.Thread(target=force_operation, daemon=True)
    force_thread.start()
    force_thread.join(timeout=5)
    assert not force_thread.is_alive(), "Force Quit blocked behind component Stop"

    call_thread.join(timeout=3)
    stop_thread.join(timeout=3)
    assert not call_thread.is_alive(), "killed MCP action did not return"
    assert not stop_thread.is_alive(), "component Stop did not finish after Force Quit"
    assert not force_errors
    assert len(force_results) == 1
    exit_code = force_results[0]
    assert exit_code != None
    assert processes[0].poll() is not None
    assert call_errors
    assert stop_finished.is_set()
    # The force-quit path already reaped the process; normal close must not
    # run a second process/dependency-stop callback.
    assert stop_calls == []


def test_connection_manager_refuses_stop_while_instance_lease_is_active():
    processes: list[IntegrationProcess] = []

    def start(_plugin_id: str, _component_id: str, _instance_ref, _config, _fingerprint) -> IntegrationProcess:
        process = spawn_bubblewrap_integration(
            (sys.executable, "-u", "-c", _SERVER)
        )
        processes.append(process)
        return process

    def stop(_plugin_id: str, _component_id: str, _instance_ref, _fingerprint) -> None:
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


def test_connection_manager_keeps_instances_and_configurations_concurrently():
    processes = {}
    starts = []

    def start(plugin_id, component_id, instance_ref, config, fingerprint):
        process = spawn_bubblewrap_integration((sys.executable, "-u", "-c", _SERVER))
        key = (instance_ref.instance_id, fingerprint)
        processes[key] = process
        starts.append((key, dict(config)))
        return process

    def stop(plugin_id, component_id, instance_ref, fingerprint):
        key = (instance_ref.instance_id, fingerprint)
        process = processes[key]
        if process.poll() is None:
            process.wait(timeout=2)
        process.close()

    tracker = IntegrationUsageTracker()
    component = ComponentRef("web.search", "searxng-mcp")
    primary = IntegrationInstanceRef(component, "primary")
    secondary = IntegrationInstanceRef(component, "secondary")
    manager = IntegrationConnectionManager(
        start_process=start, stop_process=stop, usage_tracker=tracker
    )

    primary_config = {"endpoint": "https://one.example"}
    changed_config = {"endpoint": "https://two.example"}
    first = manager.connect("web.search", "searxng-mcp", instance_ref=primary, config=primary_config)
    assert manager.connect("web.search", "searxng-mcp", instance_ref=primary, config=dict(primary_config)) is first
    second = manager.connect("web.search", "searxng-mcp", instance_ref=secondary, config=primary_config)
    third = manager.connect("web.search", "searxng-mcp", instance_ref=primary, config=changed_config)

    assert len(starts) == 3
    assert len({id(first), id(second), id(third)}) == 3
    assert manager.connect("web.search", "searxng-mcp", instance_ref=primary, config=changed_config) is third

    manager.stop("web.search", "searxng-mcp", instance_ref=primary)
    assert processes[(primary.instance_id, starts[0][0][1])].poll() == 0
    assert processes[(secondary.instance_id, starts[1][0][1])].poll() is None
    manager.stop("web.search", "searxng-mcp")
    assert all(process.poll() == 0 for process in processes.values())


def test_manager_routes_cancel_to_exact_active_operation():
    processes = []

    def start(_plugin_id, _component_id, _instance_ref, _config, _fingerprint):
        process = spawn_bubblewrap_integration((sys.executable, "-u", "-c", _SERVER))
        processes.append(process)
        return process

    def stop(_plugin_id, _component_id, _instance_ref, _fingerprint):
        process = processes[-1]
        if process.poll() is None:
            process.wait(timeout=2)
        process.close()

    manager = IntegrationConnectionManager(start_process=start, stop_process=stop)
    connection = manager.connect("web.search", "searxng-mcp")
    connection.client.call_tool = lambda *args, **kwargs: {"content": []}
    operation_id = "b" * 32
    with manager._lock:
        manager._active_operations[operation_id] = connection
    connection._active_operation_id = operation_id
    connection.client.cancel_request = lambda supplied: (
        17 if supplied == operation_id else (_ for _ in ()).throw(AssertionError())
    )

    assert manager.cancel_tool(operation_id) == 17
    with manager._active_operations_lock:
        manager._active_operations.pop(operation_id, None)
    manager.stop("web.search", "searxng-mcp")
