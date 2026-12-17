# P6 Implementation Slice 67: Worker Logical-Turn IPC Contract

**Status:** Contract defined; no production code changed.  
**betterVRAMd branch:** `vmm-sleep-wake`  
**Native Worker repository/branch:** `napolonia/llama.cpp` / `bettervramd-vmm`  
**Previous checkpoint:** `docs/P6_IMPLEMENTATION_SLICE_66_TEMP.md`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## 1. Purpose

Define the smallest bidirectional IPC contract that lets the native model-owning Worker own one complete logical model turn, including inference, Tool requests, waiting for Tool outcomes, iterative continuation, and final completion.

This is a contract/design slice only. It does not claim that the current implementation supports these commands or events.

## 2. Correlation model

Keep three identifiers distinct:

- **IPC request `id`:** Existing monotonically increasing request ID. The long-running `model_turn` command owns one IPC request ID until the entire logical turn ends.
- **`turn_id`:** Stable logical-turn ID created by Scheduler when it dispatches the user message. It is included in the `model_turn` payload and every turn event/result command.
- **`tool_call_id`:** Identifier from the model's structured Tool call. It identifies one Tool invocation within the logical turn.

The `tool_result` command has its own ordinary IPC request ID, while its payload correlates to the still-active turn and exact Tool call. Do not overload the IPC request ID as the turn or Tool-call identifier.

## 3. Commands

All commands use the existing framed envelope:

```json
{
  "version": 1,
  "id": 41,
  "command": "model_turn",
  "payload": {}
}
```

### 3.1 `model_turn`

One command represents one complete logical model turn, not one inference round.

Payload:

```json
{
  "turn_id": "turn-uuid",
  "messages": [],
  "tools": [],
  "generation": {}
}
```

- `turn_id` is required and unique among active turns on this Worker.
- `messages`, `tools`, and `generation` carry the conversation, available Tool definitions, and generation settings needed for the turn. Their contents follow the existing chat-completion request shapes; the application does not send later-round messages.
- The Worker owns every inference round and all conversation mutation after dispatch.
- The Worker does not finish this command when a model response contains Tool calls or while Tool outcomes are pending.
- The command receives one terminal IPC response only after the model produces its final answer or the turn is otherwise terminated.

### 3.2 `tool_result`

A separate command returns one terminal Tool outcome to the active turn:

```json
{
  "turn_id": "turn-uuid",
  "tool_call_id": "call-id",
  "status": "completed",
  "content": "Tool output text"
}
```

Allowed `status` values:

- `completed`: Toolbox executed the Tool successfully.
- `denied`: The user selected Not Allow. `content` explains that the Tool was not run.
- `failed`: Toolbox attempted the Tool but execution failed. `content` describes the failure for the model.

`content` is always the textual Tool result supplied to the model. The Worker appends it as the matching Tool message and continues the same logical turn. Denial and execution failure are Tool outcomes, not turn completion or inference errors.

The command acknowledges that the outcome was accepted for the identified pending Tool call. It does not wait for the full model turn to finish.

## 4. Worker-to-application events

The long-running `model_turn` request emits correlated event frames using the existing request ID:

```json
{
  "version": 1,
  "id": 41,
  "event": "turn_event",
  "data": {
    "turn_id": "turn-uuid",
    "sequence": 1,
    "type": "text_delta",
    "text": "Hello"
  }
}
```

Each event has the same `turn_id` and a monotonically increasing `sequence` within that turn.

Initial event types:

- `text_delta`: `text` contains newly generated answer text.
- `reasoning_delta`: `text` contains newly generated reasoning text when the model exposes it.
- `status`: `status` communicates a presentation-neutral Worker state such as `inference` or `waiting_for_tool_results`.
- `tool_call`: `tool_call_id`, `name`, and `arguments` describe one complete structured Tool invocation.

A Tool-call event is emitted only after its complete call data is available. The Worker registers the call as pending before emitting the event, so an immediately returned result cannot race ahead of registration.

The application boundary relays each `tool_call` to Toolbox. Toolbox/application policy determines whether approval is needed. The WebUI/CLI presents approval when required. Allow leads to execution and then a `completed` or `failed` result; Not Allow leads to a `denied` result. The application does not append Tool messages or submit follow-up inference.

The Worker may emit multiple Tool-call events from one assistant response. Each call is independently correlated by `tool_call_id`; the Worker resumes that inference turn after the outcomes for the emitted batch have arrived. This does not impose a one-at-a-time Tool execution rule.

## 5. Turn completion

After the final model answer, the Worker sends the ordinary terminal response for the original `model_turn` IPC request:

```json
{
  "version": 1,
  "id": 41,
  "ok": true,
  "result": {
    "turn_id": "turn-uuid",
    "status": "completed",
    "message": {},
    "usage": {}
  }
}
```

The terminal response is the unambiguous logical-turn completion signal consumed by Scheduler. Intermediate inference rounds, Tool-call events, Tool execution, and approval waits do not produce a terminal response.

## 6. Waiting, cancellation, and shutdown

- The native IPC reader continues accepting `tool_result` commands while the `model_turn` dispatcher waits.
- Pending Tool calls and their outcomes are stored in native Worker turn state keyed by `turn_id` and `tool_call_id`.
- The Worker waits until every Tool call in the current emitted batch has an outcome, then appends the corresponding Tool messages and continues inference.
- Existing cancellation remains correlated to the long-running `model_turn` IPC request ID. A cancellation wakes a Worker waiting for Tool outcomes and terminates that turn through its normal terminal error/cancel response.
- Worker shutdown wakes any pending turn wait and allows active dispatchers to finish their shutdown path.
- No new deadline, timeout, expiry, retry window, or automatic approval decision is introduced. An approval wait remains pending until an outcome arrives, the turn is cancelled, or the Worker shuts down.

## 7. Ownership boundaries

- **Scheduler:** Creates/owns dispatch and turn identity, submits `model_turn`, waits for its terminal response, then checks the queue and decides whether to dispatch more work or request Sleep.
- **Native Worker:** Owns inference rounds, structured Tool-call detection, pending-call state, Tool-result insertion, continuation, streaming, and final completion.
- **Application/API boundary:** Transports Worker events, calls Toolbox, presents approval, and sends `tool_result`. It does not own model continuation.
- **Toolbox:** Executes Tools and returns success/failure. It does not run inference or own the turn.

## 8. Implementation consequences

The contract requires changes on both sides of IPC:

1. Native `server-ipc` adds `model_turn` and `tool_result` dispatch, shared pending-turn state, and turn-event frames.
2. Native turn execution owns the full inference/Tool loop. It must use llama.cpp's existing chat/task machinery without returning control to Python between rounds.
3. Python `WorkerIPCClient` gains a typed turn-event callback while retaining request-ID multiplexing.
4. Python backend exposes one complete-turn operation and a correlated Tool-result operation.
5. The API/application boundary relays events and outcomes only; its existing iterative model Tool loop is retired when the Worker path is active.
6. Focused native and Python tests cover multiple Tool calls, out-of-order result arrival, denial, failure, continuation, cancellation while waiting, and one terminal response.

Do not implement this as a Python/API loop around repeated `chat_completion` calls. That would leave inference continuation outside the native Worker and violate the ownership contract.

## 9. Scope and verification

No production files changed in this slice. No tests or builds were run; this slice defines the protocol only.

Not included: implementation, Scheduler refactoring, WebUI changes, Sleep/Wake changes, or security/timeout/limit work.

## 10. Checklist

- [x] Define the complete-turn command and its input payload.
- [x] Separate IPC request, logical turn, and Tool-call correlation IDs.
- [x] Define typed streaming and Tool-call events.
- [x] Define the correlated Tool-result command and completed/denied/failed outcomes.
- [x] Define how the Worker waits and resumes without ending the turn.
- [x] Define cancellation and shutdown wake behavior without new timeouts.
- [ ] Implement native logical-turn and pending Tool-result state.
- [ ] Implement typed Python turn-event and Tool-result IPC support.
- [ ] Move the application Tool loop into the Worker boundary.
- [ ] Add focused tests and real-model acceptance.

## 11. Resume point

**Slice 68:** implement the native IPC turn-state foundation in `napolonia/llama.cpp`: command registration, pending-turn correlation, Tool-result delivery, and wait/wake behavior. Keep the change bounded to native IPC state and focused tests; do not yet move all chat inference logic or change the betterVRAMd application flow.
