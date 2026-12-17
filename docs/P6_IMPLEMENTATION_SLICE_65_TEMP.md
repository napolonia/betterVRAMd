# P6 Implementation Slice 65: Worker-Owned Turn Boundary Investigation

**Status:** Investigation complete; no production code changed.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`  
**Purpose:** Start the addendum in small, verifiable pieces. Establish what the current Worker/IPC boundary actually does before defining or implementing a complete logical-turn command.

## Working rule

Do not assume the previous implementation is correct. Existing code, tests, and docs describe the previous implementation; they do not prove that it satisfies the agreed architecture. Verify actual ownership and behavior against the addendum before reusing or extending anything.

## 1. Files and paths inspected

- `vramd/core/manager.py`
- `vramd/core/scheduler.py`
- `vramd/worker/process.py`
- `vramd/worker/ipc.py`
- `vramd/worker/pool.py`
- `vramd/inference/llama_cpp.py`
- `vramd/api/server.py`
- `docs/worker-ipc.md`

The repository tree contains Python-side Worker process/IPC management, but does not contain the native C++ worker command-dispatch implementation described by `docs/worker-ipc.md`. The native worker source/build boundary must be located and inspected before implementing a new native command.

## 2. Verified current behavior

### Manager currently owns inference execution

- `VRAMDManager` owns the inference execution path and calls `backend.generate_messages(...)` or `backend.generate(...)` for each Scheduler request.
- It prepares/wakes the model through `LifecycleController`, configures generation options, forwards streaming callbacks, waits for the backend result, and terminalizes the Scheduler request.
- The module-level comment in `vramd/core/manager.py` explicitly says: inference execution is coordinated by VRAMDManager; the Scheduler manages request state and queue ordering; LifecycleController owns the active worker/backend.

This is an actual architectural mismatch with the addendum. It is not acceptable to treat this as already satisfying Worker-owned inference.

### Scheduler currently owns request queueing, not the complete model turn

- `InferenceScheduler.submit()` creates and queues one `InferenceRequest`.
- `next_request()` claims individual requests according to queue/model selection policy.
- Its request state and completion APIs describe individual inference requests, not a logical turn that may contain several inference rounds and approval pauses.
- The current Manager execution loop consumes those requests.

### The model-owning process currently executes one inference command at a time

- `WorkerProcess` starts and owns the separate llama.cpp process and creates its `LlamaCppBackend` IPC client.
- `LlamaCppBackend.generate_messages()` sends a `chat_completion` command through `WorkerIPCClient`.
- The documented IPC command set includes `chat_completion`, `completion`, lifecycle commands, and utility commands. It does not define a complete `model_turn` command.
- The IPC response for `chat_completion` can stream events and return structured Tool calls, but that is one inference round.
- The API server currently receives the returned Tool calls, dispatches them through the plugin runtime/Toolbox path, handles approval continuation, appends Tool protocol messages, and submits follow-up inference requests.

Therefore the existing Worker process owns the loaded model and performs inference, but it does **not** currently own the complete logical model turn or the Tool approval/result loop.

### Toolbox and application boundary

- Plugin action execution is reached through the API server's `dispatch_model_tool_calls()` and plugin runtime service.
- The API server's `_run_chat_tool_loop()` owns the iterative model/Tool round orchestration.
- Approval continuation is currently persisted and resumed by the API server.
- This is the split ownership the addendum says to correct. The application still needs to present streams/approval UI and relay the decision, but it must not own inference continuation.

## 3. Piece 1 decision: define a logical-turn Worker command

The first implementation piece is the Worker command/request boundary, before moving Tool execution or changing Scheduler Sleep behavior.

Target concept:

- One Scheduler dispatch represents one logical model turn.
- The model-owning Worker receives that turn as one command, rather than receiving one independent command per inference round.
- The Worker owns the in-turn loop and does not report completion when a model response contains Tool calls or when approval is pending.
- The command remains active until the model produces its final answer or the turn terminates.
- The Worker emits correlated stream/activity events and a single terminal logical-turn result.
- The Scheduler receives logical-turn completion separately from intermediate inference and Tool events.

The eventual command will need to carry the initial structured conversation and generation settings. The exact payload and event envelope are **not finalized in this slice**. In particular, the Tool request/result and approval relay contract is intentionally deferred to the next design piece, so we do not prematurely invent a transport that the native worker cannot support.

## 4. Important implementation boundary still to inspect

Before writing production code for the new command:

- [ ] Locate the exact custom llama.cpp native worker source and its build/integration location.
- [ ] Inspect its command dispatcher, chat-completion implementation, stream event emission, and cancellation handling.
- [ ] Confirm how a long-running logical-turn command can remain pending while the application relays approval and Toolbox results.
- [ ] Define the minimal request, event, and terminal-response shapes for the Worker-owned logical turn.
- [ ] Confirm the Python IPC client can carry those events/results without making the API server the inference-loop owner.

The native worker source was not present in the repository tree inspected for this slice. Do not start a speculative Python-only implementation that merely moves the same API-owned loop behind another wrapper.

## 5. Scope boundary

This slice makes no production changes and does not claim the existing architecture is corrected.

Not included yet:

- Moving Tool-call orchestration into the Worker.
- Defining or implementing the Worker ↔ Toolbox RPC.
- Changing approval UI/relay.
- Changing Scheduler queue ownership or Sleep/Wake behavior.
- Removing the existing API-server Tool loop.
- Adding timeouts, limits, or security features.

## 6. Checklist progress

- [x] Inspect current Manager → Scheduler → backend → model Worker path.
- [x] Inspect current API-server Tool loop and approval continuation ownership.
- [x] Compare actual behavior against the architecture addendum and record the mismatch.
- [ ] Locate and inspect native llama.cpp worker command-dispatch source.
- [ ] Finalize the logical-turn Worker command/request contract.
- [ ] Implement that command in the native worker and Python IPC boundary.
- [ ] Add focused tests for the command envelope, streaming events, and logical-turn completion.

## 7. Resume point

**Resume with:** locate and inspect the native llama.cpp worker source/build integration. Then finalize the logical-turn command contract with the actual native command dispatcher in view.

Do not proceed to moving the Tool loop, Toolbox RPC, or Scheduler Sleep work until this boundary is understood and the first command piece is agreed and implemented.

**Production files changed:** none.  
**Tests run:** none.  
**Slice result:** investigation only; architectural mismatch confirmed and next concrete step recorded.
