# Integration Connections — Slice 03: MCP STDIO Client (Temporary)

**Status:** Implemented; focused local test run pending.

## Objective

Add the MCP protocol client that speaks to the already implemented application-owned Integration subprocess handle. Keep MCP protocol behavior separate from the betterVRAMd plugin JSON-RPC protocol.

## Repository findings

- `vramd/plugins/integration_process.py` already owns the child process and exposes independent binary stdin/stdout streams plus stderr diagnostics.
- The process layer deliberately contains no plugin identity, credentials, or protocol behavior.
- The pinned `danchev/searXNG` wrapper uses the MCP SDK's STDIO transport. The application therefore needs newline-delimited JSON-RPC messages, not the plugin host's `initialize` / `tools/call` protocol.
- No MCP client implementation existed in the application when this slice began.

## Implemented

- Added `vramd/plugins/mcp_stdio.py`.
- Performs MCP `initialize` with protocol negotiation and application client information.
- Sends `notifications/initialized` after a valid initialize response.
- Supports `tools/list` and `tools/call`.
- Keeps request IDs and JSON-RPC envelopes separate from plugin JSON-RPC.
- Validates response envelopes, IDs, result shapes, tool names, and argument objects.
- Captures process stderr diagnostics when the server exits before responding.
- Bounds individual MCP messages to 4 MiB.
- Does not add an MCP SDK dependency to betterVRAMd. The client uses the existing IntegrationProcess stdio streams.

## Tests added

`tests/test_plugin_mcp_stdio.py` covers:
- successful initialization, tool listing, and tool invocation against a real local stdio child process;
- rejecting tool requests before initialization;
- rejecting mismatched JSON-RPC response IDs;
- validating tool-call arguments before writing to the child.

## Explicitly not completed by this slice

- Starting the SearXNG engine Service.
- Allocating and publishing the local SearXNG endpoint.
- Starting the MCP wrapper only after Service readiness.
- Connecting MCP results to Integration instance selection, leases, and the Web Search Tool invocation path.
- Packaging the upstream engine source and complete pinned wheel inventories.

## Next slice

Implement the package-managed SearXNG Service runtime and readiness lifecycle, then connect its loopback endpoint to the MCP wrapper launch. After that, wire the MCP client into the Integration instance lifecycle and Tool dispatch path.

## Acceptance

- [ ] User runs `.venv/bin/python -m pytest -q tests/test_plugin_mcp_stdio.py tests/test_plugin_integration_process.py` and confirms the focused transport/process tests pass.
- [ ] Existing plugin JSON-RPC and mock Tool end-to-end behavior remain unchanged.
- [ ] MCP initialization and calls work against the actual pinned `searXNG==0.1.2` wrapper package, not only the local protocol fixture.
