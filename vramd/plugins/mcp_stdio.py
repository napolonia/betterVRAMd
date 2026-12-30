"""Minimal MCP client for a locally owned STDIO server process.

This transport is deliberately separate from betterVRAMd's plugin JSON-RPC
protocol. It implements the MCP initialization and tool request exchange over
the newline-delimited JSON messages used by MCP STDIO transports.
"""
from __future__ import annotations

import json
import threading
from typing import Any

from .integration_process import IntegrationProcess


MCP_PROTOCOL_VERSION = "2025-03-26"
MCP_CLIENT_NAME = "betterVRAMd"
MCP_CLIENT_VERSION = "0.1.0"
MAX_MCP_MESSAGE_BYTES = 4 * 1024 * 1024


class MCPStdioError(RuntimeError):
    """An MCP STDIO exchange failed or violated the expected protocol."""


class MCPRequestCancelledError(MCPStdioError):
    """The MCP server confirmed cancellation of an outstanding request."""


class MCPStdioClient:
    """Synchronous MCP client for one application-owned IntegrationProcess."""

    def __init__(self, process: IntegrationProcess) -> None:
        if not isinstance(process, IntegrationProcess):
            raise TypeError("process must be an IntegrationProcess")
        self._process = process
        self._next_request_id = 1
        self._initialized = False
        self._closed = False
        self._lock = threading.RLock()
        self._request_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._active_request_id: int | None = None
        self._active_operation_id: str | None = None

    @property
    def initialized(self) -> bool:
        return self._initialized

    def initialize(self) -> dict[str, Any]:
        """Negotiate MCP and send the required initialized notification."""
        with self._lock:
            if self._closed:
                raise MCPStdioError("MCP client is closed.")
            if self._initialized:
                raise MCPStdioError("MCP client is already initialized.")
            result = self._request(
                "initialize",
                {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {
                        "name": MCP_CLIENT_NAME,
                        "version": MCP_CLIENT_VERSION,
                    },
                },
            )
            if not isinstance(result, dict):
                raise MCPStdioError("MCP initialize result must be an object.")
            if result.get("protocolVersion") != MCP_PROTOCOL_VERSION:
                raise MCPStdioError("MCP server selected an unsupported protocol version.")
            if not isinstance(result.get("capabilities"), dict):
                raise MCPStdioError("MCP server did not return capabilities.")
            if not isinstance(result.get("serverInfo"), dict):
                raise MCPStdioError("MCP server did not return server information.")
            self._notify("notifications/initialized", {})
            self._initialized = True
            return result

    def list_tools(self) -> tuple[dict[str, Any], ...]:
        """Return every declared MCP tool, following protocol pagination."""
        with self._lock:
            self._require_initialized()
            tools: list[dict[str, Any]] = []
            cursor: str | None = None
            seen_cursors: set[str] = set()
            while True:
                params = {} if cursor is None else {"cursor": cursor}
                result = self._request("tools/list", params)
                if not isinstance(result, dict) or not isinstance(result.get("tools"), list):
                    raise MCPStdioError("MCP tools/list result must contain a tools array.")
                page = result["tools"]
                if any(not isinstance(item, dict) for item in page):
                    raise MCPStdioError("MCP tools/list returned an invalid tool record.")
                tools.extend(page)
                next_cursor = result.get("nextCursor")
                if next_cursor is None:
                    return tuple(tools)
                if not isinstance(next_cursor, str) or not next_cursor:
                    raise MCPStdioError("MCP tools/list returned an invalid pagination cursor.")
                if next_cursor in seen_cursors:
                    raise MCPStdioError("MCP tools/list repeated a pagination cursor.")
                seen_cursors.add(next_cursor)
                cursor = next_cursor

    def call_tool(
        self, name: str, arguments: dict[str, Any], *, operation_id: str | None = None,
        on_started: Any = None,
    ) -> dict[str, Any]:
        """Invoke one named MCP tool and correlate it with its Tool event."""
        with self._state_lock:
            self._require_initialized()
            if not isinstance(name, str) or not name.strip():
                raise ValueError("MCP tool name must be non-empty text.")
            if not isinstance(arguments, dict):
                raise TypeError("MCP tool arguments must be an object.")
            if operation_id is not None and (
                not isinstance(operation_id, str)
                or len(operation_id) != 32
                or any(char not in "0123456789abcdef" for char in operation_id)
            ):
                raise ValueError("operation_id must be a durable Tool event ID.")
            if self._active_operation_id is not None:
                raise MCPStdioError("Another MCP Tool operation is already active.")
            self._active_operation_id = operation_id
        try:
            result = self._request(
                "tools/call",
                {"name": name, "arguments": arguments},
                on_started=on_started,
            )
            if not isinstance(result, dict):
                raise MCPStdioError("MCP tools/call result must be an object.")
            return result
        finally:
            with self._state_lock:
                if self._active_operation_id == operation_id:
                    self._active_operation_id = None

    @property
    def active_request_id(self) -> int | None:
        with self._state_lock:
            return self._active_request_id

    def cancel_request(self, operation_id: str) -> int:
        """Send MCP notifications/cancelled for the exact active Tool event."""
        with self._state_lock:
            if self._active_operation_id != operation_id or self._active_request_id is None:
                raise MCPStdioError("The requested MCP Tool operation is no longer active.")
            request_id = self._active_request_id
        self._notify(
            "notifications/cancelled",
            {"requestId": request_id, "reason": "User requested cancellation"},
        )
        return request_id

    def mark_process_terminated(self) -> None:
        """Retire the session after its owning process has been force-quit."""
        with self._state_lock:
            self._initialized = False
            self._closed = True

    def close(self) -> None:
        """Send the MCP exit notification without owning process reaping."""
        with self._lock:
            if self._closed:
                return
            try:
                if self._initialized and self._process.poll() is None:
                    # MCP uses the exit notification; there is no shutdown request.
                    self._notify("exit", {})
            finally:
                self._initialized = False
                self._closed = True

    def _require_initialized(self) -> None:
        if self._closed:
            raise MCPStdioError("MCP client is closed.")
        if not self._initialized:
            raise MCPStdioError("MCP client must initialize before sending requests.")

    def _request(self, method: str, params: dict[str, Any], *, on_started: Any = None) -> Any:
        with self._request_lock:
            with self._state_lock:
                request_id = self._next_request_id
                self._next_request_id += 1
                self._active_request_id = request_id
            try:
                self._write({
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "method": method,
                    "params": params,
                })
                if on_started is not None:
                    if not callable(on_started):
                        raise TypeError("on_started must be callable.")
                    on_started()
                while True:
                    message = self._read()
                    if "method" in message:
                        if "id" in message:
                            raise MCPStdioError("MCP server-initiated requests are not supported.")
                        # Notifications, including cancellation acknowledgements,
                        # are independent of the outstanding request.
                        continue
                    if type(message.get("id")) is not int or message["id"] != request_id:
                        raise MCPStdioError("MCP server returned a response with an unexpected request id.")
                    if "error" in message:
                        error = message["error"]
                        if not isinstance(error, dict):
                            raise MCPStdioError("MCP server returned a malformed JSON-RPC error.")
                        code = error.get("code")
                        detail = error.get("message")
                        if code == -32800:
                            raise MCPRequestCancelledError(
                                f"MCP request {method!r} was cancelled by the server."
                            )
                        raise MCPStdioError(
                            f"MCP request {method!r} failed"
                            + (f" ({code})" if isinstance(code, int) else "")
                            + (f": {detail}" if isinstance(detail, str) else ".")
                        )
                    if "result" not in message:
                        raise MCPStdioError("MCP server response did not contain a result.")
                    return message["result"]
            finally:
                with self._state_lock:
                    if self._active_request_id == request_id:
                        self._active_request_id = None

    def _notify(self, method: str, params: dict[str, Any]) -> None:
        self._write({
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
        })

    def _write(self, message: dict[str, Any]) -> None:
        try:
            encoded = json.dumps(
                message, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ).encode("utf-8")
            if len(encoded) > MAX_MCP_MESSAGE_BYTES:
                raise MCPStdioError("MCP request exceeds the message size limit.")
            with self._write_lock:
                self._process.stdin.write(encoded + b"\n")
                self._process.stdin.flush()
        except MCPStdioError:
            raise
        except Exception as exc:
            raise MCPStdioError("Could not write to the MCP server process.") from exc

    def _read(self) -> dict[str, Any]:
        try:
            raw = self._process.stdout.readline(MAX_MCP_MESSAGE_BYTES + 2)
        except Exception as exc:
            raise MCPStdioError("Could not read from the MCP server process.") from exc
        if not raw:
            diagnostics = self._process.diagnostics()
            suffix = f" stderr: {diagnostics}" if diagnostics else ""
            raise MCPStdioError(f"MCP server process exited before responding.{suffix}")
        if len(raw) > MAX_MCP_MESSAGE_BYTES + 1 or not raw.endswith(b"\n"):
            raise MCPStdioError("MCP server message is oversized or missing its newline delimiter.")
        try:
            message = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MCPStdioError("MCP server emitted an invalid JSON-RPC message.") from exc
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            raise MCPStdioError("MCP server emitted an invalid JSON-RPC envelope.")
        return message


__all__ = [
    "MCP_CLIENT_NAME",
    "MCP_CLIENT_VERSION",
    "MCP_PROTOCOL_VERSION",
    "MAX_MCP_MESSAGE_BYTES",
    "MCPStdioClient",
    "MCPStdioError",
    "MCPRequestCancelledError",
]
