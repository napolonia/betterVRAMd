# P6 Implementation Slice 66: Native Worker IPC Investigation

**Status:** Native boundary inspected; no production code changed.  
**betterVRAMd branch:** `vmm-sleep-wake`  
**llama.cpp repository/branch:** `napolonia/llama.cpp` / `bettervramd-vmm`  
**Architecture reference:** betterVRAMd `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`  
**Previous checkpoint:** `docs/P6_IMPLEMENTATION_SLICE_65_TEMP.md`

## Working rule

Do not assume the previous implementation is correct. Verify actual behavior and ownership against the addendum. Existing code and tests are evidence of the previous design, not proof that the required behavior is present.

## 1. Native source and build integration located

The native model-owning worker implementation is in the separate `napolonia/llama.cpp` repository, branch `bettervramd-vmm`.

Inspected:

- `tools/server/server-ipc.cpp`
- `tools/server/server-ipc.h`
- `tools/server/server.cpp`
- `tools/server/server-chat.cpp`
- `tools/server/server-context.cpp`
- `tools/server/server-http.cpp`
- `tools/server/CMakeLists.txt`
- `docs/bettervramd-vmm/ARCHITECTURE.md`
- `docs/bettervramd-vmm/DEVELOPMENT_STATUS.md`

Build integration is explicit: `tools/server/CMakeLists.txt` compiles `server-ipc.cpp/.h` into `llama-server-impl`, which is linked into the `llama-server` executable. The native source is therefore present and part of the custom worker build.

## 2. Verified native Worker behavior

### Existing IPC command dispatcher

`server_ipc_context::dispatch()` currently recognizes:

- `completion`
- `chat_completion`
- `apply_template`
- `tokenize`
- `props`
- `sleep`
- `wake`
- `shutdown`

There is no logical `model_turn` command and no Tool-result/approval-resume command.

For `chat_completion`, the dispatcher calls the existing `routes.post_chat_completions` handler once. It streams the handler's response chunks as correlated IPC `event: chunk` frames, then sends one terminal response. This is one inference round, not a complete logical turn.

### Native IPC request concurrency

The native IPC reader loop receives command frames and dispatches ordinary commands on independent detached threads. Response/event writes are serialized by a write mutex. It tracks active requests and waits for active dispatchers during shutdown.

This means the existing transport is not inherently restricted to one outstanding native command. The Python `WorkerIPCClient` is also multiplexed and correlates multiple outstanding requests by ID.

Potential architectural use: a long-running logical-turn command could remain pending while a separate correlated IPC command delivers a Tool outcome/approval decision. However, the current dispatcher has no such command, shared pending-turn state, or wait/resume contract. This is a possibility supported by the transport shape, not an implemented capability.

### Current stream direction

Current native IPC events flow from the Worker to the Python parent:

- `chunk` events for completion/chat-completion streams.
- `diagnostic` events for optional completion diagnostics.

There is no existing application-to-Worker event/reply mechanism attached to an active inference request. The command reader can receive a separate command while another command is running, but a new command and the active turn's waiting state must be explicitly correlated and coordinated.

### Toolbox integration is explicitly disabled in managed IPC mode

In `server_run_instance()`, native IPC mode rejects configurations enabling server-connect, server tools, or MCP features. This is intentional for the current managed worker mode.

The target architecture does not require native llama.cpp to execute plugin Tools. The separate betterVRAMd Toolbox should continue to execute them. The native Worker needs a way to emit a Tool request and await the corresponding result from the application/Toolbox boundary, then continue the same model turn.

### Native server task queue and idle Sleep

The llama.cpp server has its own internal task queue and task-processing thread. The betterVRAMd command builder currently passes `--sleep-idle-seconds -1`, disabling native idle Sleep.

That is consistent with the agreed ownership direction: the external betterVRAMd Scheduler should decide when the model Worker Sleeps. The native Worker executes Sleep/Wake when commanded; its own autonomous idle timer must not compete with Scheduler policy.

## 3. Confirmed architecture gap

The native Worker owns the loaded model and can execute one inference request at a time per current backend usage, but the complete Tool turn is not implemented inside it.

Current path:

1. Python sends `chat_completion`.
2. Native IPC dispatcher calls one chat-completion route.
3. Native route performs one model inference round and streams the response.
4. Python backend assembles/parses any structured Tool calls after that round.
5. API server executes/dispatches Tools and manages approval continuation.
6. API server submits a later inference request to continue.

Target path:

1. Scheduler dispatches one logical turn to the model-owning Worker.
2. Worker owns inference and streaming for that turn.
3. Worker emits a Tool request event.
4. Application boundary relays that request to Toolbox and presents approval.
5. A correlated result/decision command returns the outcome to the still-pending Worker turn.
6. Worker feeds the outcome into the same conversation and continues inference.
7. Worker emits one logical-turn completion.
8. Scheduler checks its queue and decides continue or Sleep.

## 4. Design consequence for the next piece

The native IPC transport already has two useful properties:

- Correlated request IDs and streaming events.
- Ability to receive a separate command while another command is still executing.

But it lacks the logical-turn state machine and the correlated Tool wait/resume protocol.

The next design piece must define:

- The logical-turn command and its input payload.
- Event types emitted by that command, including text/reasoning stream data, Tool request, status/approval-wait, and final completion.
- A separate command for returning a Tool outcome to a specific pending logical turn.
- How the native turn handler waits for that outcome while the IPC reader continues accepting commands.
- How Allow, Not Allow, and Tool failure are represented to the model.
- How cancellation and process shutdown interact with a waiting logical turn, without introducing new timeouts.
- How one logical turn uses the native server task queue without allowing intermediate Tool rounds to be reported as completed turns.

Do not implement this contract by moving the existing Python/API loop into a wrapper around repeated `chat_completion` commands. That would preserve the same ownership split under a different name.

## 5. Scope boundary

No production files were changed in either repository in this slice. No tests or builds were run; this was source inspection only.

Not included:

- Implementing the logical-turn command.
- Implementing Tool request/result IPC.
- Moving API-server Tool orchestration.
- Changing Manager or Scheduler.
- Changing Sleep/Wake behavior.
- Adding timeouts, limits, or security work.

## 6. Checklist progress

- [x] Locate the native llama.cpp Worker source and build integration.
- [x] Inspect the native IPC command dispatcher and stream event emission.
- [x] Inspect native task queue and idle Sleep configuration.
- [x] Confirm managed IPC mode currently disables llama.cpp's own Tools/MCP integration.
- [x] Confirm transport can receive independent commands while another command is active.
- [ ] Define the logical-turn Worker command and event contract.
- [ ] Define the correlated Tool outcome/approval resume command.
- [ ] Implement the native Worker logical-turn state machine and IPC protocol.
- [ ] Add focused native IPC tests for pending turn, Tool request, result delivery, continuation, and terminal completion.

## 7. Resume point

**Resume with Slice 67:** design the minimal bidirectional logical-turn IPC contract using the actual native dispatcher and Python multiplexed client inspected here. Keep this as a contract/design slice first; do not begin broad implementation until the command/event shapes and correlation model are clear.

