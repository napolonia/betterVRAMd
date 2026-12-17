# P6 Implementation Slice 69: Native model-turn route integration investigation

**Status:** Source-path investigation complete; implementation not yet changed.
**Native repository:** `napolonia/llama.cpp`
**Native branch:** `bettervramd-vmm`
**betterVRAMd branch:** `vmm-sleep-wake`

## Slice 68 validation

The user rebuilt the native tree with:

- `cmake -S . -B build-cuda -DLLAMA_BUILD_TESTS=ON`
- `cmake --build build-cuda --target test-server-ipc -j2`
- `ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure`

Result: **1/1 test passed** (`test-server-ipc`, 3.43 seconds). The pending-turn foundation and `tool_result` transport are build- and test-verified on the user's machine.

## Verified native route path

Inspected `tools/server/server-ipc.cpp/.h`, `tools/server/server-context.cpp`, `tools/server/server-http.h`, and `tools/server/server-task.h`.

- `server_routes::post_chat_completions` parses the OpenAI chat request with `oaicompat_chat_params_parse`, then calls `handle_completions_impl`.
- `handle_completions_impl` posts native `server_task` objects to the existing server task queue and returns either a complete JSON response or a streaming SSE response.
- The task carries `req.ipc_request_id`, so native task execution already preserves the original IPC request correlation.
- A non-streaming route response exposes the complete OpenAI chat completion JSON in `server_http_res::data`.
- A streaming route response exposes SSE chunks through `server_http_res::next`; tool-call deltas can be fragmented across chunks and must be reassembled before a complete Tool-call batch is registered/emitted.
- The IPC reader dispatches commands on independent threads. This permits the long-running `model_turn` dispatcher to wait while a separate `tool_result` command is accepted and acknowledged.
- The existing route can be reused internally by the native dispatcher for each inference round. If the dispatcher retains the logical messages, handles the stream, detects complete Tool calls, waits for results, appends assistant/tool messages, and invokes the next round itself, the full turn remains Worker-owned. The API server must not perform this loop.
- The internal route's SSE stream is OpenAI-formatted. The new IPC turn event stream needs a native SSE decoder/accumulator that handles fragmented frames, partial JSON chunks, reasoning deltas, text deltas, Tool-call argument deltas, terminal finish reason, and stream errors.

## Implementation boundary for the next slice

Do not implement the turn loop by calling Python/API inference repeatedly. Implement the native dispatcher around the existing native route/task machinery.

Next slice should add and test the native SSE-to-turn-event accumulator first, then connect it to `model_turn`:
1. Preserve original IPC request ID and logical `turn_id`.
2. Decode each route SSE frame and emit ordered `turn_event` frames.
3. Reassemble all Tool calls in a response before registering and emitting the batch.
4. Wait for all correlated `tool_result` outcomes.
5. Append the assistant Tool-call message and corresponding Tool messages to the in-memory conversation.
6. Invoke the native chat route again without returning control to the application.
7. Emit one terminal IPC response only after the final model answer or cancellation/error.

No production code changed in Slice 69. No timeout, limit, or security behavior was added. No native build/test was run in this investigation slice.

## Resume point

Slice 70: implement the native SSE accumulator and focused parser tests. Then integrate it into the `model_turn` dispatcher.