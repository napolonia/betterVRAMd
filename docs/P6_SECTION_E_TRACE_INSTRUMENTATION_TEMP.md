# P6 Section E: correlated native Tool-call diagnostics

**Status:** Implemented on GitHub; awaiting pull/build and user-side validation.
**betterVRAMd branch:** `vmm-sleep-wake`
**llama.cpp branch:** `bettervramd-vmm`
**Purpose:** Expose the complete real-model native chat path under the existing betterVRAMd debug flag. This is diagnostic instrumentation only. It does not change prompt construction, model templates, Tool selection, Tool dispatch, approval behavior, or inference continuation.

## Trace stages

Every application trace line uses the `[CHAT_TRACE ...]` prefix and carries the Scheduler request ID. The llama.cpp fork labels its own transport identifier as `ipc_request`; correlate the two processes by the shared logical `turn` ID on the native model-turn path. The rendered-prompt line uses the same IPC request ID as the matching `llama_ipc_received` line.

| Boundary | Trace marker | What it establishes |
|---|---|---|
| Tool discovery | `tool_catalog` | Exact Tool definitions and schemas made available to the conversation. |
| Manager → Worker | `manager_to_worker` | Structured messages, Tool definitions, generation options and selected model. |
| Backend → llama IPC | `backend_to_llama_ipc` | Payload serialized by the Python backend for the native Worker command. |
| llama.cpp IPC entry | `llama_ipc_received` | Payload received by the fork's IPC dispatcher. |
| llama.cpp request construction | `llama_generation_input`, `llama_http_request` | Messages, Tools and generation parameters passed into the native chat-completion route for each round. |
| Rendered prompt | `llama_rendered_prompt` | Actual rendered prompt string after llama.cpp chat-template processing, correlated to the matching IPC-entry line by IPC request ID. |
| llama.cpp result | `llama_round_complete`, `llama_structured_tool_call` | Finish reason, generated text byte count, structured Tool-call count and each parsed structured call. |
| llama.cpp → backend | `llama_ipc_event`, `backend_from_llama_ipc` | Typed Worker events and final native response received by betterVRAMd. |
| API Tool boundary | `api_received_tool_call`, `api_to_worker_tool_result` | Parsed call passed to Toolbox and exact result/denial/failure returned to the pending Worker turn. |
| Worker completion | `worker_event`, `worker_final` | Status/Tool-call events and final response recognized by Manager. |

## Existing debug flag and terminal routing

- Python trace messages use the existing `VRAMDConfig.debug` logging level.
- When debug is enabled, WorkerProcess appends llama.cpp's supported `--verbose` flag. The llama.cpp fork's `SRV_DBG` trace messages are therefore enabled.
- When debug and console logging are enabled, llama.cpp stdout/stderr inherit the application's terminal instead of being discarded or captured only in `llama-server.log`. In this mode, llama.cpp output is not duplicated to that file. The application logger continues using its configured file handler.
- No local config file is edited by this implementation. The active runtime config remains the user's local `.local` configuration.

## Fixture restart handling

The live test plan now requires checking the mock fixture's runtime and conversation Tool availability before each model prompt and after switching models. If it exited, restart it using the existing activation script and verify its state again before sending another prompt. A helper's prior `Runtime: running` output alone is not sufficient.

## Files changed

### betterVRAMd

- `vramd/core/manager.py`: logs request-scoped messages, Tools, generation settings, Worker events and final response.
- `vramd/api/server.py`: logs the discovered Tool catalog, native Tool-call arguments and result delivery.
- `vramd/inference/llama_cpp.py`: logs the payload crossing Python → llama IPC, typed events and the final IPC response.
- `vramd/worker/process.py`: enables llama.cpp verbose logging under the existing debug flag and routes it to the terminal when console logging is enabled.
- `tests/test_worker_process_integration.py`: asserts that debug mode adds `--verbose` and inherits stdout/stderr for console logging.
- `docs/P6_SECTION_E_LIVE_TEST_PLAN_TEMP.md`: updated prompt and fixture restart checks.
- `docs/P6_SECTION_E_LIVE_TEST_RESULTS_TEMP.md`: records shutdown and pending validation.

### llama.cpp

- `tools/server/server-ipc.cpp`: logs IPC payload receipt, each generation-round request, structured Tool-call batches, finish reason, and Tool-result receipt.
- `tools/server/server-context.cpp`: logs the actual rendered prompt after chat-template processing.

## Validation still required

1. Pull both branches and rebuild the custom llama.cpp worker executable.
2. Run `tests/test_worker_process_integration.py` plus focused Manager, API, backend and WorkerProcess tests, then Python compile checks.
3. Start the app using the existing local configuration with debug enabled.
4. Confirm terminal output contains both `[CHAT_TRACE ...]` application lines and llama.cpp `CHAT_TRACE` lines.
5. Confirm the same request ID/turn ID can be followed across both processes and that `llama_rendered_prompt` is present.
6. Verify the mock fixture remains alive before each model prompt; restart it if it exits.
7. Re-run Phase 2 using the revised explicit Instruct prompt, then diagnose the first boundary where Tool definitions or structured calls disappear.

**Important:** Logging prompt messages, Tool schemas, arguments and results can expose conversation content in the terminal. Use only the dedicated test conversation during this diagnostic run. No secrets or credentials should be entered into that conversation.


## Plugin lifetime follow-up: HTTP handler parent-death signal

The mock fixture was being killed immediately after a successful `/start` response. A full `strace -ff -e trace=all` capture established the cause:

- The API's short-lived HTTP handler thread creates the Bubblewrap process.
- Bubblewrap sets `PR_SET_PDEATHSIG` to `SIGKILL` for its supervised process tree via `--die-with-parent`.
- The plugin completes JSON-RPC `initialize`, and the API sends HTTP 200.
- The handler thread exits; Bubblewrap receives `SIGKILL` immediately afterward, then its sandbox child exits.
- `libseccomp.so.2` is opened successfully and the plugin's initialize request is read and answered. The library is not the cause.

`vramd/plugins/linux_launcher.py` now creates Bubblewrap from a dedicated daemon guard thread. That creator thread remains blocked in `Popen.wait()` for the Bubblewrap process lifetime, preserving the intended `--die-with-parent` behavior without tying the plugin to an individual HTTP request. Normal plugin host shutdown still terminates and reaps the process. Focused launcher tests verify that the creator thread remains alive until the child exits and that a child using `PR_SET_PDEATHSIG` survives the short-lived HTTP handler thread.

**Validation:** 70 focused launcher, sandbox-launcher, host, runtime-service, mock-runtime integration and process-connection tests passed. On the live API, the fixture remained `running` with a PID after the start request and its HTTP handler had completed; explicit `/stop` returned `stopped` with exit code 0 and no plugin processes remained.
