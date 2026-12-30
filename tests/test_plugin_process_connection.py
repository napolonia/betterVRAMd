from __future__ import annotations

import sys
import threading
from queue import Queue

import pytest

from vramd.plugins.linux_launcher import spawn_bubblewrap_plugin
from vramd.plugins.process_connection import LinuxPluginRPCConnection
from vramd.plugins.rpc import PluginRPCError, PluginRPCProtocolError, PluginRPCRemoteError


def test_unbounded_action_rpc_returns_when_plugin_process_is_killed():
    connection = object.__new__(LinuxPluginRPCConnection)
    connection._request_lock = threading.Lock()
    connection._state_lock = threading.Lock()
    connection._active_request_id = None
    connection._next_id = 1
    connection._messages = Queue()
    connection._process = type("ExitedProcess", (), {"poll": lambda self: -9})()
    connection._reader_error = None
    connection._write = lambda message: None

    with pytest.raises(PluginRPCError, match="exited during RPC request with code -9"):
        connection.request("tools/call", {"componentId": "test", "actionId": "echo"}, timeout=None)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux Unix credential transport required")
def test_linux_process_connection_runs_json_rpc_lifecycle_over_dedicated_pipes():
    source = (
        "import json, os, socket, sys\n"
        "os.write(int(sys.argv[3]), json.dumps({'child-pid': os.getpid()}).encode() + b'\\n')\n"
        "endpoint=socket.socket(fileno=int(sys.argv[2]))\n"
        "endpoint.sendmsg([b'BVRCH1\\x00example.plugin'])\n"
        "endpoint.close()\n"
        "for line in sys.stdin:\n"
        "    message=json.loads(line)\n"
        "    if 'id' in message:\n"
        "        method=message['method']\n"
        "        result={'protocolVersion':'1'} if method=='initialize' else {}\n"
        "        print(json.dumps({'jsonrpc':'2.0','id':message['id'],'result':result}), flush=True)\n"
        "        if method=='shutdown':\n"
        "            break"
    )
    launched = spawn_bubblewrap_plugin(
        "example.plugin",
        lambda fd, status_fd: (sys.executable, "-c", source, "--", str(fd), str(status_fd)),
    )
    connection = LinuxPluginRPCConnection(launched)
    try:
        assert connection.pid == launched.pid
        assert connection.credential_channel.pid == launched.pid
        assert connection.request(
            "initialize",
            {"protocolVersion": "1", "pluginId": "example.plugin"},
            timeout=2,
        ) == {"protocolVersion": "1"}
        connection.notify("initialized", {})
        assert connection.request("shutdown", {}, timeout=2) == {}
        assert connection.wait(timeout=2) == 0
    finally:
        connection.close()
        if connection.poll() is None:
            connection.terminate()
            connection.wait(timeout=2)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux Unix credential transport required")
def test_linux_process_connection_surfaces_remote_json_rpc_errors():
    source = (
        "import json, os, socket, sys; "
        "os.write(int(sys.argv[3]), json.dumps({'child-pid': os.getpid()}).encode() + b'\\n'); "
        "endpoint=socket.socket(fileno=int(sys.argv[2])); "
        "endpoint.sendmsg([b'BVRCH1\\x00example.plugin']); endpoint.close(); "
        "line=sys.stdin.readline(); message=json.loads(line); "
        "print(json.dumps({'jsonrpc':'2.0','id':message['id'],"
        "'error':{'code':-32001,'message':'denied'}}), flush=True)"
    )
    launched = spawn_bubblewrap_plugin(
        "example.plugin",
        lambda fd, status_fd: (sys.executable, "-c", source, "--", str(fd), str(status_fd)),
    )
    connection = LinuxPluginRPCConnection(launched)
    try:
        with pytest.raises(PluginRPCRemoteError, match="denied") as caught:
            connection.request("restricted", {}, timeout=2)
        assert caught.value.code == -32001
    finally:
        connection.close()
        if connection.poll() is None:
            connection.terminate()
            connection.wait(timeout=2)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux Unix credential transport required")
def test_linux_process_connection_reports_sigkill_without_action_deadline():
    source = (
        "import json, os, socket, sys; "
        "os.write(int(sys.argv[3]), json.dumps({'child-pid': os.getpid()}).encode() + b'\\n'); "
        "endpoint=socket.socket(fileno=int(sys.argv[2])); "
        "endpoint.sendmsg([b'BVRCH1\\x00example.plugin']); endpoint.close(); "
        "sys.stdin.readline(); os.kill(os.getpid(), 9)"
    )
    launched = spawn_bubblewrap_plugin(
        "example.plugin",
        lambda fd, status_fd: (sys.executable, "-c", source, "--", str(fd), str(status_fd)),
    )
    connection = LinuxPluginRPCConnection(launched)
    try:
        with pytest.raises(PluginRPCError, match="exited during RPC request"):
            connection.request("tools/call", {}, timeout=None)
    finally:
        connection.close()
        if connection.poll() is None:
            connection.kill()
            connection.wait(timeout=2)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux Unix credential transport required")
def test_linux_process_connection_rejects_mismatched_response_id():
    source = (
        "import json, os, socket, sys; "
        "os.write(int(sys.argv[3]), json.dumps({'child-pid': os.getpid()}).encode() + b'\\n'); "
        "endpoint=socket.socket(fileno=int(sys.argv[2])); "
        "endpoint.sendmsg([b'BVRCH1\\x00example.plugin']); endpoint.close(); "
        "line=sys.stdin.readline(); message=json.loads(line); "
        "print(json.dumps({'jsonrpc':'2.0','id':message['id']+1,'result':{}}), flush=True)"
    )
    launched = spawn_bubblewrap_plugin(
        "example.plugin",
        lambda fd, status_fd: (sys.executable, "-c", source, "--", str(fd), str(status_fd)),
    )
    connection = LinuxPluginRPCConnection(launched)
    try:
        with pytest.raises(PluginRPCProtocolError, match="does not match"):
            connection.request("initialize", {}, timeout=2)
    finally:
        connection.close()
        if connection.poll() is None:
            connection.terminate()
            connection.wait(timeout=2)


def test_active_request_id_is_visible_only_while_request_is_outstanding():
    from queue import Queue
    import threading

    connection = object.__new__(LinuxPluginRPCConnection)
    connection._request_lock = threading.Lock()
    connection._write_lock = threading.Lock()
    connection._state_lock = threading.Lock()
    connection._active_request_id = None
    connection._next_id = 1
    connection._messages = Queue()
    connection._reader_error = None
    connection._process = type("RunningProcess", (), {"poll": lambda self: None})()
    written = threading.Event()

    def write(message):
        written.set()

    connection._write = write
    result = []
    started = []

    thread = threading.Thread(
        target=lambda: result.append(
            connection.request(
                "tools/call", {}, timeout=2,
                on_started=lambda: started.append(connection.active_request_id),
            )
        )
    )
    thread.start()
    assert written.wait(timeout=1)
    assert connection.active_request_id == 1
    assert started == [1]
    connection._messages.put({"id": 1, "result": {"ok": True}})
    thread.join(timeout=1)

    assert not thread.is_alive()
    assert result == [{"ok": True}]
    assert connection.active_request_id is None

