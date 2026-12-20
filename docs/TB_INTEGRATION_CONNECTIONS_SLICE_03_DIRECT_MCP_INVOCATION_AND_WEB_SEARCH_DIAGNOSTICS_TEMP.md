# Integration Connections — Slice 03: Direct MCP Invocation and Web Search Diagnostics (Temporary)

**Status:** Complete. The installed Web Search Tool passed real-model end-to-end acceptance after the sandbox DNS correction. The separate model-independent test endpoint is implemented but its manual query-only exercise is deferred; it is not a blocker for accepting the working chat Tool path.
**Parent:** [Integration Connections and Lifecycle](TB_INTEGRATION_CONNECTIONS_TEMP.md)
**Previous slice:** [Slice 02 — Integration subprocess launch](TB_INTEGRATION_CONNECTIONS_SLICE_02_INTEGRATION_SUBPROCESS_LAUNCH_TEMP.md)
**Branch:** `vmm-sleep-wake`

## 1. Objective

Provide a direct, application-owned way to invoke the declared Web Search action with user-supplied arguments, inspect its real result, and diagnose failures at the MCP boundary. The installed chat Tool path is accepted on successful real-model end-to-end use. The direct endpoint remains an additional diagnostic/test seam, not a prerequisite for accepting chat invocation.

This slice addresses the first real-model report:

- The model appeared to call `web-search.search`.
- The call arguments were `{"query":"Web","engines":["Google Search","Bing Search"],"language":"Chinese","max_results":5}`, despite the user's request being about current Python 3.14 release notes.
- The action returned only `integration_tool_error: Tool action reported failure.`
- The user suspects the model invocation succeeded but the Web Search operation itself did not.

Do not assume the malformed query caused the underlying failure. First make the actual MCP response and error observable, then test the Tool directly with a minimal query.

## 2. Confirmed implementation facts

Repository inspection at the start of this slice found:

- `packages/web-search/manifest.json` (package version 0.2.3)
- `packages/web-search/service.py` (writes `searxng.log` in the Service data directory) declares the Web Search action and maps it to MCP tool `web_search` on Integration component `searxng-mcp`.
- The action requires only `query`; categories, engines, language, max_results, and time_range are optional.
- `vramd/plugins/integration_connections.py` validates arguments against the MCP tool's discovered input schema and calls the native MCP client.
- `vramd/api/server.py::_invoke_declared_tool_action` dispatches the declared action to that Integration.
- When the MCP response has `isError: true`, the API currently replaces it with a generic `integration_tool_error` and discards the returned error content.
- `IntegrationConnection.call_tool` also replaces raised `MCPStdioError` details with a generic message.

These are the first diagnostic gaps to address. Preserve the existing application-owned authorization, Tool/action schema, Integration lifecycle, and MCP boundary.

## 3. Scope

### In scope

1. Trace the full direct invocation path from the declared Web Search action through Integration selection/connection, MCP `tools/call`, the SearXNG wrapper, and the local SearXNG HTTP endpoint.
2. Preserve useful MCP protocol errors and `isError` result content through the application error/event boundary. Report the failing layer and safe diagnostic details without leaking credentials or dumping unbounded server output.
3. Add a direct Web Search test path that does not require a model, chat completion, or model-generated arguments. Prefer the smallest existing application-owned API/UI seam; do not create a second Tool execution implementation or bypass the normal declared-action dispatch and validation.
4. Start with only the required argument, `query`. Verify a simple known query and inspect the raw MCP result and normalized Tool result.
5. Test optional arguments separately only after the minimal call succeeds. Confirm accepted engine names and language values from the actual MCP tool schema/wrapper rather than guessing from UI labels or model output.
6. Compare the direct-call result with a real-model call using the same intended query. Determine whether any remaining failure is in model argument generation, the action schema, MCP wrapper, SearXNG endpoint, or result translation.
7. Add focused regression tests for success, MCP `isError`, protocol/request failure, malformed/invalid arguments, and preservation of actionable error information.
8. Capture SearXNG's own verbose engine diagnostics in a private, rotating file under the Toolbox-managed Service data directory, without enabling its development debugger/reloader.

### Out of scope

- Replacing SearXNG or adding another search provider.
- Rewriting the model's native tool-call generation or prompt strategy before the direct Tool path is proven.
- General MCP transport expansion, remote MCP, or Streamable HTTP.
- A second execution path that bypasses normal authorization, action validation, Integration connection ownership, or operation leases.
- Broad application-wide logging/telemetry infrastructure or unrelated Toolbox UI redesign.
- Changing the accepted package/provider architecture or adding package setup/download code.

## 4. Implementation sequence

- [ ] Inspect the installed package's declared MCP `web_search` input schema and actual wrapper behavior.
- [ ] Inspect the SearXNG HTTP response path and determine how the wrapper handles non-success HTTP responses, empty results, and JSON decoding.
- [x] Preserve MCP `isError` text and raised protocol error details through `IntegrationConnection` and `_invoke_declared_tool_action`; persist bounded failure detail in the durable Tool event.
- [x] Add `POST /v1/plugins/tools/test` as a model-independent entry point that delegates to the existing `invoke_plugin_action` authorization, event, availability, and declared-action dispatch path. It requires a real conversation scope and does not invoke a model.
- [x] Add bounded SearXNG DEBUG logging to a private Service-data log (`searxng.log`, 2 MiB with two rotated backups), while keeping SearXNG's development `debug` setting disabled. The log captures the engine/network exception path independently of `vramd.log`.
- [x] Confirm the installed Tool through a real-model chat request after the DNS correction; MCP returned 10 results with `isError: false`.
- [x] Confirm that the real-model path reaches the managed SearXNG Service and returns results through the declared Tool action.
- [ ] Optional follow-up: exercise `/v1/plugins/tools/test` with query-only arguments and individually verify optional arguments. This is supplementary endpoint coverage, not a blocker for Slice 03 acceptance.

## 5. Acceptance criteria

- The installed Web Search Tool can be selected and invoked through the normal model-facing chat Tool path.
- The declared action reaches the package-managed SearXNG MCP wrapper and engine, executes an external search, and returns results to the model.
- MCP `isError` content and protocol failures remain visible as bounded, actionable error details instead of collapsing to a generic message.
- The DNS/network configuration required by the managed Service works inside the existing sandbox without broadening the mount to the host `/etc` tree.
- Focused tests cover the changed error propagation and direct invocation endpoint implementation.
- SearXNG engine diagnostics are available while the Service is running in its managed data directory, with bounded rotation and private file permissions.
- Existing MCP start/stop behavior and Web Search package startup remain intact.

The separate `/v1/plugins/tools/test` endpoint is implemented as a diagnostic/test seam. Its manual query-only exercise and optional-argument isolation are useful follow-up coverage, but are not prerequisites for accepting the real-model chat path.

## 6. Direct test API

The direct invocation endpoint accepts exactly these fields:

- `plugin_id`
- `component_id`
- `action_id`
- `arguments` (JSON object)
- `conversation_id` (an existing conversation where the Tool is available)

Example request path: `POST /v1/plugins/tools/test`. The endpoint creates the normal durable Tool event and invokes the same trusted action dispatcher as chat. It does not create a model request. Existing availability and approval rules still apply.

## 7. Initial evidence and constraints

- The focused MCP stdio tests passed: 6 tests.
- The focused Toolbox navigation tests passed: 19 tests.
- The user confirmed the Web Search Integration starts and stops without the previous MCP `shutdown (-32601)` error.
- The package's Tool action schema requires `query` only. The reported model call supplied optional engine and language values, but those values have not yet been validated against the wrapper's actual accepted values.
- The current API error mapping is known to discard MCP error content; this must be corrected before diagnosing another opaque failure.

## 8. Progress

- [x] Record the first real-model invocation failure and its exact arguments.
- [x] Audit the Web Search manifest mapping and current MCP/API error propagation.
- [x] Implement useful MCP error propagation.
- [x] Implement the direct action test path.
- [x] Implement SearXNG-specific diagnostic logging and focused entrypoint coverage.
- [x] Verify installed-package Web Search through real-model chat after fixing sandbox DNS; the MCP call returned 10 results with `isError: false`.
- [x] Confirm the user-facing Tool path is accepted. Model answer synthesis quality is outside Tool/Integration acceptance.
- [x] Close Slice 03. The model-independent endpoint remains available for supplementary manual coverage; optional-argument isolation is not a release gate for this slice.

## 9. Real-model end-to-end acceptance evidence

After the Bubblewrap DNS correction, the user ran a real chat request: “Please search web and tell me in summary what is the meaning of Web.” The model invoked `web-search.search` with `query="Web"`, `engines=["google"]`, and `language="en"`. The MCP call completed with `isError: false` and returned 10 search results; the model then produced a response. The user confirmed that the answer synthesis was weak but explicitly accepted the Tool behavior as correct.

This verifies the installed package's real model-facing path across Tool selection/dispatch, the MCP STDIO client and wrapper, the managed SearXNG Service, sandbox DNS/network access, result return, and model response. The separate `/v1/plugins/tools/test` endpoint is implemented and delegates to the same trusted action path; its manual query-only invocation and optional-argument isolation remain supplementary checks, not conditions for closing this slice. Model answer quality is outside this slice's Tool/Integration correctness criteria.

## 10. References

- [Integration Connections parent task](TB_INTEGRATION_CONNECTIONS_TEMP.md)
- [Slice 02 — Integration subprocess launch](TB_INTEGRATION_CONNECTIONS_SLICE_02_INTEGRATION_SUBPROCESS_LAUNCH_TEMP.md)
- `packages/web-search/manifest.json`
- `packages/web-search/integration.py`
- `vramd/plugins/integration_connections.py`
- `vramd/plugins/mcp_stdio.py`
- `vramd/api/server.py::_invoke_declared_tool_action`
- `tests/test_plugin_mcp_stdio.py`
- `tests/test_plugin_chat_tool_loop_integration.py`


## 8. Sandbox DNS diagnosis and correction

The installed SearXNG Service log confirmed that the local HTTP endpoint and SearXNG engine dispatch were running, but upstream engines could not resolve external hosts:

- DuckDuckGo and Google CSE raised `curl_cffi` `DNSError` for their hostnames.
- The Radio Browser engine independently failed `socket.getaddrinfo` with temporary name-resolution failure.
- Host-side WSL DNS/HTTPS checks succeeded, while the managed Service process failed. Its network capability was already enabled; this was not a missing network permission.

Root cause: Bubblewrap starts from an empty environment and minimal mount namespace, but the shared launcher did not expose host resolver configuration. Network-enabled processes therefore had sockets but no usable `/etc/resolv.conf`.

Implementation now adds a shared, narrow resolver-config mount path:

- Network-enabled Bubblewrap launches bind `/etc/resolv.conf` read-only and also expose `/etc/hosts` and `/etc/nsswitch.conf` read-only when present.
- The host resolver file's symlink is resolved before binding, while the sandbox destination remains the conventional `/etc/...` path.
- The trusted bootstrap adds matching exact-path Landlock read-only grants.
- The host's full `/etc` tree is not mounted. Network-disabled processes are unchanged.
- Missing or invalid host `/etc/resolv.conf` causes a network-enabled launch to fail clearly rather than starting with broken DNS.

Focused regression coverage was added to `tests/test_plugin_bubblewrap.py` and `tests/test_plugin_sandbox_bootstrap.py`. The user subsequently confirmed that a real-model Web Search succeeded after this correction. The model-independent application endpoint is implemented and delegates to the same trusted action path. Its manual query-only exercise and optional-argument isolation remain supplementary diagnostics, not acceptance blockers; Slice 05's deterministic chat-path regression provides automated trusted-dispatch coverage.
