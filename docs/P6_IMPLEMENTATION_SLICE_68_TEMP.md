# P6 Implementation Slice 68: Native IPC Pending-Turn State

**Status:** Native IPC foundation implemented; native build/test execution pending.  
**Native repository/branch:** `napolonia/llama.cpp` / `bettervramd-vmm`  
**betterVRAMd branch:** `vmm-sleep-wake`  
**Previous checkpoint:** `docs/P6_IMPLEMENTATION_SLICE_67_TEMP.md`

## 1. Scope

Implement the native IPC state and correlated Tool-result delivery needed by the Worker-owned logical-turn protocol. Keep this slice below the inference-loop layer.

## 2. Changes in native llama.cpp

Files changed:

- `tools/server/server-ipc.h`
- `tools/server/server-ipc.cpp`
- `tests/test-server-ipc.cpp`

### Pending-turn state

The IPC context now exposes native turn-state operations for the future logical-turn dispatcher:

- `begin_turn(turn_id, request_id)` creates one active turn associated with the original long-running IPC request ID and rejects duplicate active turn IDs.
- `register_tool_calls(turn_id, tool_call_ids)` registers a batch of unique, non-empty Tool-call IDs before events are emitted.
- `wait_for_tool_results(turn_id, tool_call_ids)` waits until every call in the requested batch has an outcome, then returns outcomes in the original call order.
- `end_turn(turn_id)` removes the active turn state.

Tool-call IDs cannot be registered twice within one turn. Multiple results can arrive independently and in any order.

### `tool_result` IPC command

The native dispatcher now accepts:

```json
{
  "version": 1,
  "id": 32,
  "command": "tool_result",
  "payload": {
    "turn_id": "turn-uuid",
    "tool_call_id": "call-id",
    "status": "completed",
    "content": "Tool output"
  }
}
```

- Accepts `completed`, `denied`, and `failed` outcomes.
- Acknowledges accepted results immediately, independently of the original turn request.
- Rejects malformed payloads, unknown turns, unknown Tool calls, and duplicate results.
- Stores the complete outcome for the owning turn waiter.

### Wait wake-up behavior

- Cancellation of the original turn IPC request wakes its pending Tool-result wait.
- Worker stop/shutdown wakes pending waits.
- No new deadline, timeout, expiry, or automatic decision was introduced.

## 3. Focused native tests added

`tests/test-server-ipc.cpp` now covers:

- Two Tool results arriving in reverse order while the turn resumes only after both arrive.
- Returned results retaining registered call order.
- Unknown Tool-call rejection.
- Duplicate Tool-result rejection.
- Denial outcome retention.
- Cancellation waking a pending turn wait.
- Worker shutdown waking a pending turn wait.

The existing parallel request cancellation, pre-dispatch cancellation, shutdown-drain, and client-disconnect tests remain in the same target.

## 4. Important boundary

This is the IPC state foundation, not a complete logical-turn implementation:

- The `tool_result` command is registered and functional against an active turn state.
- The future native `model_turn` dispatcher is not implemented yet and does not yet call `begin_turn`, register calls, emit turn events, or invoke the wait operation.
- Existing `chat_completion` behavior and the betterVRAMd Python/API Tool loop are unchanged.
- No production inference flow has been moved in this slice.

This separation is intentional. Slice 69 should connect the new state to a native `model_turn` dispatcher and its event stream, without moving the application boundary in the same change.

## 5. Verification

Native test target: `test-server-ipc`.

From the llama.cpp checkout on branch `bettervramd-vmm`:

```bash
cmake -S . -B build-cuda -DLLAMA_BUILD_TESTS=ON
cmake --build build-cuda --target test-server-ipc -j2
ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
```

The implementation was reviewed against the current IPC dispatcher and existing test fixture, but no native build or test execution was available during this slice. User validation is required before marking the behavior verified.

## 6. Resume point

**Slice 69:** implement the native `model_turn` dispatcher and turn-event emission using this state API. The dispatcher must register each complete Tool-call batch before emitting its event, wait for the corresponding outcomes, feed them into the same model turn, and send one terminal response only after final completion. Keep Python/API changes for a later slice.
