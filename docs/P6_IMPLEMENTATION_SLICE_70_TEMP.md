# P6 Implementation Slice 70: Native chat SSE accumulator

**Status:** Implemented; native build and focused tests pending user validation.
**Native repository:** `napolonia/llama.cpp`
**Native branch:** `bettervramd-vmm`
**betterVRAMd branch:** `vmm-sleep-wake`

## Changes

Added `tools/server/server-ipc-events.h/.cpp` with `server_ipc_sse_accumulator`.

The accumulator:
- Accepts arbitrary byte fragments and reconstructs SSE lines and data frames, including CRLF and LF line endings.
- Ignores SSE comments and accepts usage-only frames without `choices`.
- Emits ordered `reasoning_delta` and `text_delta` events.
- Reassembles fragmented Tool-call IDs, function names, and argument strings by Tool-call index.
- Parses completed Tool arguments as JSON objects and emits one complete `tool_calls` batch when the inference round supplies its finish reason.
- Emits `round_complete` with the backend finish reason.
- Reports malformed SSE JSON, malformed Tool-call deltas, incomplete Tool-call identity/name, and invalid/non-object Tool arguments as errors.

Added the new source/header to the native `llama-server-impl` CMake target.

Added focused tests to `tests/test-server-ipc.cpp` for:
- Arbitrarily fragmented SSE input and CRLF/LF handling.
- Text delta handling.
- Fragmented Tool-call name and argument reassembly.
- Complete JSON Tool-call batch and finish-reason ordering.
- Reasoning/text event ordering.
- Rejection of invalid Tool-call JSON arguments.

## Scope boundary

This slice provides the parser/accumulator foundation only. It is not yet called by a `model_turn` dispatcher, does not yet invoke the chat route, does not yet send `turn_event` IPC frames, and does not yet append Tool messages or resume inference. Those are subsequent integration work.

No timeout, limit, or security behavior was added.

## Validation

User validation pending. Run the focused native build/test command below before treating this slice as verified:

```bash
{
cd ~/llama.cpp
cmake -S . -B build-cuda -DLLAMA_BUILD_TESTS=ON
cmake --build build-cuda --target test-server-ipc -j2
ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
} | wl-copy
```

## Resume point

After this parser passes, integrate it into the native `model_turn` dispatcher: invoke the native chat route, translate accumulated events into correlated IPC `turn_event` frames, register/emit complete Tool-call batches, wait for the corresponding `tool_result` outcomes, append assistant/tool messages, and continue the same Worker-owned turn.
