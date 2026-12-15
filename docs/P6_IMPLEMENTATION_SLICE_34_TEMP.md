# betterVRAMd P6 Implementation Slice 34: Iterative Chat Tool Loop

**Status:** Implemented and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 33 Trusted Model Tool-call Dispatch

## Goal

Complete the ordinary model → Tool → model interaction for scheduler-backed chat requests. After a trusted one-pass dispatch, feed the assistant's structured Tool calls and the corresponding Tool outcomes back to the same model, allowing it to interpret results, make another bounded Tool call if needed, or produce the final user-facing answer.

The model remains responsible for interpreting Tool results and deciding what to do next. betterVRAMd enforces loop limits, request ownership, availability, authorization, event persistence, cancellation, and safe failure behavior.

## Scope

1. Add a bounded orchestration loop to scheduler-backed persistent chat streaming. Keep non-chat, demo, and direct synchronous paths unchanged.
2. Preserve each round's exact private request context and Tool catalog snapshot. Every follow-up request gets a newly built catalog for the same trusted conversation and a new scheduler request ID.
3. After a model returns Tool calls, validate and dispatch the complete batch through the Slice 33 trusted dispatcher.
4. Build the next inference context using the assistant's structured `tool_calls` message followed by one `tool` result message per dispatched call, preserving call IDs and deterministic order.
5. Include safe completed/failed Tool outcomes in follow-up context. Never inject raw internal exceptions, approval tokens, credential values, or private runtime metadata.
6. Continue until the model returns a normal answer, an approval is required, the model returns an invalid/rejected batch, the request is cancelled, or a strict maximum Tool round/request budget is reached.
7. Treat `awaiting_approval` as a pause, not a failure or a reason to continue. Return the approval request and durable event ID to the client; do not dispatch later calls or start another inference round.
8. Keep Tool event persistence authoritative. Follow-up messages are transient inference context; they must not create duplicate Tool executions or replay persisted events after restart.
9. Preserve streaming behavior across rounds: stream each model text/thinking event as it arrives, keep the same outer chat response, and emit one terminal completion with aggregate usage/timing and structured Tool activity.
10. Ensure cancellation/disconnect stops the active inference request and prevents another round from being submitted.

## Implementation constraints

- The originating request's catalog is the only authority for resolving that round's returned function names.
- A follow-up request receives a fresh catalog, registered before its worker can claim it, and its own private conversation context.
- Tool definitions remain application-supplied scheduler options. Client request payloads cannot add or override them.
- Model-provided Tool names never become plugin/component/action identities.
- Every action continues through `BetterVRAMdAPI.invoke_plugin_action`, preserving current availability, authorization, and durable event checks.
- Bound total rounds, total Tool calls, per-round calls, follow-up message size, and aggregate Tool result bytes. Exceeding a bound must stop safely with a clear incomplete/error outcome.
- Never continue automatically after an approval-required result. Approval continuation is a separate trusted operation and remains outside this slice.
- Never automatically retry a failed Tool action.
- Do not persist transient follow-up prompts as ordinary user messages or make them eligible for normal chat history selection.
- Do not change the existing conversation message schema solely to represent Tool activity; durable Tool events remain the source of truth for activity history.

## Implementation delivered

- Added `_run_chat_tool_loop` to scheduler-backed persistent chat streaming. It dispatches each model Tool-call batch using the originating scheduler request ID, then submits follow-up inference with the assistant `tool_calls` message and matching `tool` result messages.
- Every follow-up gets a new scheduler request, a fresh conversation Tool catalog, and a private catalog/context snapshot registered before worker execution. Tool definitions are rebuilt from current availability rather than copied from the previous request.
- Preserves streamed content/thinking events in the same outer SSE response. The terminal choice includes ordered `tool_rounds`, flattened Tool results, and aggregate Tool calls; usage totals are aggregated across model rounds.
- Approval-required outcomes pause immediately and are returned with the durable event ID. Invalid batches and limits stop without another model submission. Individual Tool failures are returned to the model as safe Tool-result messages so it can recover or explain the failure.
- Enforces at most 4 Tool rounds, 32 total calls, 1 MiB aggregate Tool-call argument payload, 256 KiB per outcome/result transfer, and 1 MiB aggregate outcome/result transfer. Oversized results are replaced with a bounded omission marker. Disconnect checks prevent another round from being queued.
- Retry follow-up requests are linked to the original persistent user message; ordinary chat follow-ups retain the existing trusted conversation context. No transient Tool protocol messages are written as ordinary conversation messages.

## Focused tests

Added `tests/test_plugin_chat_tool_loop.py` covering:
- one Tool round followed by a final model answer;
- multiple sequential Tool rounds with a fresh catalog/request snapshot each round;
- assistant Tool-call and matching Tool-result message construction, order, and call-ID preservation;
- failed Tool outcomes passed safely to the model;
- approval-required result pausing without a follow-up request;
- round and result-payload limits;
- disconnect preventing another scheduler submission.

Run the focused validation:
```bash
.venv/bin/python -m pytest tests/test_plugin_chat_tool_loop.py tests/test_plugin_model_tool_dispatch.py -q
.venv/bin/python -m compileall -q vramd/api/server.py
```

## Explicit non-goals

- Approval UI or the user-facing activity renderer.
- Approval continuation after the user chooses Allow once, Always allow, or Deny.
- Automatic retry of failed Tool actions.
- Agent execution.
- Toolbox UI or Integration/MCP implementation.
- Broad test-suite execution.

**Validation status:** User-run focused validation on 2026-12-15: `tests/test_plugin_chat_tool_loop.py`, `tests/test_plugin_model_tool_dispatch.py`, `tests/test_plugin_chat_tool_delivery.py`, and `tests/test_plugin_invocation_events.py` — **19 passed in 5.15s**. The compileall command was not included in the reported result.

## Exit criteria

A scheduler-backed chat can complete a bounded multi-round model/Tool interaction. Each Tool action is resolved from the catalog snapshot of the exact request that produced it and runs only through the trusted invocation path. Tool outcomes are returned to the model in correct protocol order. Approval pauses execution, and no restart or retry path replays a Tool event.
