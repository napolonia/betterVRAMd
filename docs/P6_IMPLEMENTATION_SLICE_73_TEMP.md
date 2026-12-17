# P6 Implementation Slice 73: API approval and Worker-turn handoff investigation

**Status:** Investigation complete; no production code changed.  
**Repository/branch:** `napolonia/betterVRAMd` / `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`  
**Previous slice:** `docs/P6_IMPLEMENTATION_SLICE_72_TEMP.md`

## Purpose

Trace the existing chat Tool dispatch, approval, and continuation lifecycle before replacing the API-owned inference loop with native Worker turn events.

## Verified current path

- The API's `_run_chat_tool_loop()` owns the current multi-round loop. It receives one inference result, dispatches model Tool calls, appends assistant Tool-call and Tool-result messages, and submits each follow-up inference through the Manager.
- `dispatch_model_tool_calls()` resolves model function names against the request's trusted Tool catalog, invokes the plugin action path, and returns completed, failed, or awaiting-approval outcomes.
- When approval is required, `_run_chat_tool_loop()` stores a continuation snapshot containing the current message list, Tool batch/outcomes, model/options, conversation context, and accumulated usage.
- The API sends a paused terminal chat response. The browser then calls `/v1/plugins/approvals/resolve`.
- Approval resolution updates the persisted Tool event and returns the continuation handle when one is bound to that approval/event pair.
- The browser then opens `/v1/chat/continuations/stream`, and the API claims the snapshot and submits a new Manager inference request. This is the current continuation mechanism that must be retired for native Worker turns.

## Required migration

- A native `model_turn` must stay pending across Tool execution and approval.
- The API receives native `tool_call` turn events, resolves them against the originating request's trusted Tool catalog, and dispatches Toolbox actions.
- For completed/failed actions, the API sends the corresponding `tool_result` independently to the same Worker turn.
- For approval-required actions, the approval UI remains usable, but approval resolution must deliver the resulting completed/denied/failed Tool outcome to the still-pending Worker turn. It must not create a new Manager inference request.
- The Worker alone appends Tool protocol messages and performs continuation inference.
- The API continues to stream Worker text/reasoning/status events and existing Tool activity/approval UI events to the browser.
- Scheduler/Manager ownership and Sleep policy are a separate later migration; this API bridge must not silently claim to solve them.

## Important implementation detail

The existing browser approval flow is two HTTP requests: resolve approval, then start a continuation stream. The native Worker contract instead requires the original logical turn to remain pending. The next implementation must bridge approval resolution to the original pending turn, while preserving the browser's approval interaction and avoiding a second inference submission. This requires an application-owned mapping from approval/event identity to the live Worker turn and pending Tool-call identity, plus a way for the original stream handler to consume the resolved outcome.

## Scope

- No production code changed.
- No tests run.
- No new timeout, limit, or security behavior.
- Existing API-owned Tool loop remains active until the replacement path is implemented and validated.

## Resume point

Slice 74: implement the API-side live-turn handoff foundation. First add a focused, thread-safe registry that associates a live Worker turn with its originating request, logical turn ID, and pending Tool-call IDs, and allows approval resolution to deliver outcomes to the waiting turn. Keep it separate from inference continuation logic; do not make the API append model messages or submit follow-up inference.
