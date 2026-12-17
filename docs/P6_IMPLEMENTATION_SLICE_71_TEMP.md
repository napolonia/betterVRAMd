# P6 Implementation Slice 71: Native Worker-owned model-turn dispatcher

**Status:** Implemented and user-validated in the native Worker.  
**Native repository/branch:** `napolonia/llama.cpp` / `bettervramd-vmm`  
**Application repository/branch:** `napolonia/betterVRAMd` / `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`  
**Protocol contract:** `docs/P6_IMPLEMENTATION_SLICE_67_TEMP.md`

## Purpose

Connect the native IPC pending-turn state and SSE accumulator to llama.cpp's actual chat-completion route. A single `model_turn` IPC request now runs inference rounds inside the native Worker and remains open across Tool-result waits and continuation.

## Native changes

- Added `model_turn` dispatch to `server-ipc.cpp`.
- Validates `turn_id`, conversation `messages`, optional `tools`, and optional `generation`.
- Invokes llama.cpp's existing `routes.post_chat_completions` internally with streaming enabled. Each round uses the Worker's current conversation state.
- Converts accumulated reasoning/text deltas into correlated `turn_event` frames with monotonically increasing per-turn sequence numbers.
- Registers every complete Tool-call batch before emitting `tool_call` events, preventing a result from arriving before the call is registered.
- Keeps the original IPC request open while waiting for all results in the current Tool-call batch.
- Appends the assistant Tool-call message and matching Tool result messages inside the Worker, then starts the next inference round.
- Returns one terminal response containing the final assistant message only after a round completes without Tool calls.
- Cleans up pending-turn state and cancellation bookkeeping when the command ends.

## Focused tests added

- Text-only model turn emits inference/text events and one terminal response.
- Tool-call model turn emits a correlated Tool event, waits for `tool_result`, appends assistant/Tool messages internally, runs a continuation round, and returns the post-Tool final answer.
- Existing pending-turn, cancellation, shutdown, and SSE accumulator tests remain in the same `test-server-ipc` target.

## Scope and known boundary

- This implements the native Worker-side command path. It does **not** yet switch betterVRAMd's Python backend/API to submit `model_turn` or relay `turn_event` and `tool_result`; those are subsequent application-side slices.
- Scheduler-owned dispatch/completion/Sleep integration is not implemented by this slice.
- The API's previous Tool loop is not yet retired. Do not treat the end-to-end architecture as complete.
- No timeouts, limits, or security behavior were added.

## Validation

User validation completed successfully:

```text
cmake configure: successful
cmake build --target test-server-ipc: successful
ctest -R '^test-server-ipc

## Resume point

Next, connect the betterVRAMd Python IPC client/backend transport: support the long-running `model_turn` request, surface correlated `turn_event` callbacks while the request remains pending, and submit separate `tool_result` commands without moving inference continuation back into Python/API code.
: 1/1 passed (2.93 seconds)
```

The target includes Slice 70's SSE accumulator and Slice 71's native dispatcher tests. Both are now verified by this run.

## Resume point

After native tests pass, continue with the betterVRAMd Python IPC client/backend transport: support the long-running `model_turn` request, surface correlated `turn_event` callbacks while the request remains pending, and submit separate `tool_result` commands without moving inference continuation back into Python/API code.
