# P6 Implementation Slice 75: Native Worker-turn chat integration boundary

**Status:** Investigation complete; no production code changed.  
**Repository/branch:** `napolonia/betterVRAMd` / `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`  
**Previous slice:** `docs/P6_IMPLEMENTATION_SLICE_74_TEMP.md`

## Verified current execution path

- The streamed chat API submits a normal `InferenceRequest` through `VRAMDManager.submit_request()`. The API then relays Scheduler events to the HTTP stream.
- Manager's scheduler execution path obtains the model backend and calls `backend.generate_messages(...)` for structured chat requests. It does not call `run_model_turn()`.
- `LlamaCppBackend.run_model_turn()` and `submit_tool_result()` exist, but no Manager/Scheduler execution path invokes them. Calling these methods directly from the API would bypass the agreed queue and Worker lifecycle ownership.
- The API's `_run_chat_tool_loop()` still owns Tool-call dispatch, approval pause, Tool protocol message construction, and follow-up inference submissions for the current path.
- `dispatch_model_tool_calls()` already resolves model function names against the trusted request-scoped Tool catalog and conversation context. Native Worker Tool events can be adapted to this dispatch path, but must retain the Scheduler request ID as the application-side identity.
- The browser approval handler currently treats the absence of a `continuation_handle` as an unavailable continuation. Native Worker approval must instead return an explicit indication that the outcome was delivered to a still-running turn; the original SSE request remains responsible for receiving the final answer.
- Approval resolution must route deny, successful execution, and failed execution to the registry as Worker statuses `denied`, `completed`, and `failed` respectively. The content sent to the Worker must be a serialized safe Tool outcome.

## IPC callback constraint

`WorkerIPCClient._dispatch_response()` invokes `on_turn_event` synchronously on the IPC reader thread. A callback that calls `submit_tool_result()` would wait for an acknowledgement that only the same reader thread can receive. That would deadlock the IPC channel.

Therefore, the API-side event callback must only enqueue the event and return. A separate consumer must process queued events, dispatch Toolbox actions, register approval mappings, and submit completed/failed Tool results. Approval-pending calls remain registered until the browser resolves them.

## Required next implementation boundary

The missing integration seam is Manager/Scheduler ownership of a complete logical model turn:

1. Represent a logical model-turn submission in the Scheduler request path, preserving queue ordering, request identity, cancellation, model lifecycle, persistence, and normal terminalization.
2. In the Manager's worker execution path, detect that request kind and invoke backend `run_model_turn()` instead of `generate_messages()`. The Manager remains the scheduler execution adapter; it must not implement the Tool loop.
3. The API supplies the original messages, trusted Tool definitions, and generation settings as the model-turn payload. It consumes typed Worker events through a non-blocking queue and bridges Tool calls to the existing Toolbox dispatch code.
4. Approval resolution delivers the outcome to the original native turn through `LiveWorkerTurnRegistry`. It must not create a continuation inference request for native turns.
5. The native `model_turn` terminal response becomes the one completed Scheduler request and final chat response. The legacy API-owned Tool loop remains for backends that do not support native model turns.

Do not bypass Manager/Scheduler by reaching into LifecycleController or a backend instance from the HTTP handler. Do not move Tool execution into llama.cpp. Do not add deadlines, timeouts, limits, or security behavior.

## Validation

Source inspection only. No production code or tests changed in this slice.

## Resume point

Slice 76: implement the minimal Scheduler/Manager request-kind seam for native logical turns, with focused tests proving that normal requests still use `generate_messages()` and native turn requests invoke `run_model_turn()` through the existing queued Worker lifecycle. Keep Tool event/approval bridging separate until this seam is verified.
