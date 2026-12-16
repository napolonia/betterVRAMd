# betterVRAMd P6 Implementation Slice 36: Resume Chat After Tool Approval

**Status:** Implementation complete; focused validation passed; source review complete; deterministic HTTP/SSE continuation validation passed  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 35 Approval-Gated Tool Continuation

## Goal

After Slice 35 resolves an exact pending Tool event with Allow once or Remember, resume the paused model/Tool conversation with that action's safe result, then stream the model's follow-up response through a new scheduler-backed chat stream. Deny must close the paused turn without another model request.

The continuation must be owned by the server. The browser must not be able to supply or alter prior messages, model options, Tool-call protocol data, action identity, arguments, or Tool results.

## Scope

1. Capture a bounded, application-owned continuation snapshot when `_run_chat_tool_loop` pauses for approval. Bind it to the exact conversation, originating user turn, approval request, durable Tool event, model, generation options, Tool-call batch, and current loop budgets.
2. Keep the snapshot in a bounded, expiring in-memory store. Do not persist one-time approval tokens, runtime credentials, or executable authority. A process restart invalidates pending in-memory approvals and continuations; the durable Tool event remains an audit record.
3. Ensure a paused batch can resume deterministically. Preserve the assistant Tool-call message and append the approved Tool result for the exact call ID. Calls later in the same batch must not be silently executed or replayed; represent them as safely not executed and terminate or continue only under an explicitly defined policy.
4. Extend approval resolution so Allow once and Remember return an opaque continuation handle only when a matching continuation snapshot exists. Deny consumes the exact approval and cancels the event without returning a continuation handle.
5. Add a streaming continuation endpoint that accepts only the opaque handle. It atomically claims it, rebuilds a fresh Tool catalog from current availability, creates a new scheduler request snapshot, and resumes the model loop using the stored protocol context and remaining budgets.
6. Reuse the existing queued streaming/SSE machinery for content, reasoning, progress, cancellation, terminal metadata, Tool rounds, and aggregate usage. Do not create a second independent inference or streaming implementation.
7. Make continuation handles single-use, short-lived, conversation-bound, and non-enumerable. Concurrent/repeated claims, expired handles, missing snapshots, or mismatched approval/event pairs fail closed and never resubmit inference.
8. Keep the original persistent user message as the owner of the turn. Link every follow-up scheduler request to that same message. Do not create synthetic user messages or persist transient Tool protocol messages as chat history.
9. Preserve existing round/call/result byte limits across the pause. A resumed continuation cannot reset its budgets or exceed Slice 34 limits.
10. Return safe, bounded errors and never expose the continuation snapshot, approval token, internal catalog mapping, or raw plugin/runtime exception.

## Security and lifecycle constraints

- The approval request and Tool event must be paired before the continuation is claimable.
- The continuation snapshot is created only by the server from the exact in-flight loop state.
- The client supplies only the opaque continuation handle to the streaming endpoint.
- Approval action execution remains exclusively in Slice 35's trusted `resolve_plugin_approval` path.
- A completed Tool event cannot be executed again by continuation.
- The approved Tool result is derived from the durable event/outcome produced by Slice 35, not client input.
- The follow-up catalog is freshly built and request-owned; old opaque model function names are not reusable.
- If the process restarts, the continuation is unavailable. The system must report a stable expired/unavailable result rather than guessing or reconstructing model state from client data.
- Deny never submits follow-up inference.
- Disconnect/cancellation prevents further rounds and releases the claimed continuation safely without making it replayable after the action has already executed.

## Implementation progress

- Added `vramd/plugins/chat_continuations.py`: bounded (128-entry default), 1 MiB snapshot cap, five-minute TTL, opaque SHA-256-indexed handles, scope binding, isolated JSON snapshots, explicit discard, and atomic single-use claims.
- Added focused store tests covering mutation isolation, scope binding, expiry, concurrent claims, capacity, JSON/size validation, and discard.
- Initialized the ephemeral store on `BetterVRAMdAPI`.
- When the Tool loop pauses for approval, it now snapshots the server-owned messages, Tool-call batch/outcomes, model/options, conversation context, usage totals, and remaining loop/byte budgets. The snapshot is associated with the exact approval-request ID and durable Tool-event ID.
- Allow once / Remember returns the opaque continuation handle only after the matching Tool event completes successfully. Deny and failed outcomes discard the binding. Approval/event binding expires after five minutes and is single-consumption.
- Added focused tests for exact approval/event pairing and binding expiry.
- Added the server-side claim/reconstruction path: it atomically consumes the handle, checks the durable Tool event is completed and belongs to the same conversation, reconstructs the assistant Tool-call message, sources the approved result from the durable event, and marks later undispatched calls as not executed. This path does not invoke any Tool action.
- Added focused tests for approved-result reconstruction, skipped calls, cross-conversation rejection, and single-use claims.
- Added `POST /v1/chat/continuations/stream`. It accepts only the opaque handle, conversation ID, and `stream=true`; it restores the original model/options/priority/context, rebuilds a fresh Tool catalog, links scheduler requests to the original user message, and streams through the existing SSE path.
- Resumed Tool loops restore prior rounds, usage totals, and bounded loop/byte counters. The approved Tool result is already in the reconstructed messages, so the action is not dispatched again.
- Extended scheduler requests with an isolated structured-message snapshot so assistant `tool_calls` metadata and `tool` result messages survive queue normalization and reach the inference backend. Persistent conversation context is rebuilt from the database, then the trusted transient Tool-protocol tail is reattached in order; these protocol messages are not written to conversation history. The llama.cpp chat adapter now preserves those protocol fields in both text-only and multimodal formatting paths.
- Added coverage for restored loop accounting, rejection of client-supplied messages, scheduler preservation of structured Tool protocol, and llama.cpp text-chat preservation. Focused validation passed on the implementation branch: continuation/approval/authorization (40 tests), scheduler/llama.cpp chat (53 tests), manager queue submission (16 tests), and API plugin/continuation routes (22 tests; 174 deselected). End-to-end continuation streaming through a live model still needs runtime validation.

## Follow-up source review

Reviewed the current implementation in `vramd/plugins/chat_continuations.py`, `vramd/api/server.py`, `vramd/web/app.js`, and the focused continuation/approval tests on 2026-12-16.

Confirmed:

- Continuation state is held in a bounded in-memory store; only a digest of the opaque handle is retained as the lookup key.
- Approval resolution returns a handle only after the exact approved Tool event has completed successfully.
- The continuation endpoint rejects extra client-supplied fields and claims the handle once, scoped to the requested conversation.
- The server verifies the completed durable Tool event, reconstructs the assistant Tool-call protocol message, and obtains the approved result from the event record.
- The resumed request restores the original model, generation options, priority, conversation context, Tool protocol tail, prior rounds, usage totals, and remaining limits.
- Follow-up scheduler requests are linked to the original user message.
- If a continuation snapshot could not be preserved, the WebUI explicitly reports that the action was approved but the paused response is unavailable; it does not pretend the model resumed.
- Deny removes the approval card and does not submit continuation inference.

No source-level security or state-ownership defect was confirmed during this review.

### Validation closeout

The deterministic positive HTTP/SSE continuation test was run locally and passed (**1 passed, 196 deselected**). It creates a persisted user turn and completed approved Tool event, claims a server-owned continuation, submits the reconstructed messages through the scheduler-backed stream path, verifies the final SSE answer, confirms the new request is linked to the original user message, and checks that the continuation handle cannot be replayed. The test uses a controlled scheduler event publisher and does not load a model.

The test parser was corrected to ignore SSE metadata events without choices and collect streamed content from all available choices. This was a test assertion/parsing correction; no production streaming behavior was changed by that follow-up.

Slice 36's deterministic continuation acceptance gap is closed. A live-model approval → resume → streamed-answer check remains a separate runtime acceptance item for the model-driven Tool path. The real Qwen Tool-call format issue remains tracked separately in Slice 38.

## Implementation approach

- Introduce a private bounded continuation store on `BetterVRAMdAPI`, with atomic create/claim/expire semantics and a short TTL.
- Extend the approval pause result from the Tool loop to register the exact paused context and associate the opaque handle with the approval request/event pair.
- Add a streaming route dedicated to continuation, reusing the existing stream response and scheduler submission helpers.
- Refactor only the minimum shared streaming setup needed to avoid duplicating the current `/v1/chat/completions` execution path.
- Keep WebUI approval cards/activity rendering outside this slice.

## Focused tests

Add tests covering:
- Allow once and Remember produce a continuation only for their exact pending approval/event pair.
- Deny produces no continuation and never schedules another model request.
- Continuation appends the correct assistant Tool-call and Tool-result protocol messages with the original call ID.
- Later calls in a paused batch are never executed twice or replayed.
- Fresh Tool catalog and request snapshot are created for the resumed round.
- Original conversation/user-message ownership and request linkage are preserved.
- Remaining round/call/byte budgets survive the approval pause.
- Expired, repeated, concurrent, unknown, and process-restart-invalidated handles fail closed.
- Client-supplied message, options, Tool calls, action identity, arguments, or results cannot override stored continuation state.
- Streaming content/reasoning, cancellation, and terminal usage metadata remain correct.
- No continuation request is submitted for Deny or when the approved event is not completed successfully.

## Explicit non-goals

- Approval cards, activity timeline, or WebUI work.
- Agent Tool execution or approvals.
- Integration/MCP flows.
- Persisting executable continuation state across process restarts.
- Automatic retries of Tool actions.
- Global approval policies.

## Exit criteria

An Allow once or Remember decision executes only its exact pending action, then resumes the same bounded chat turn through a fresh scheduler request and streams the model's follow-up answer. Deny never resumes. The client cannot forge or modify continuation context, and all existing Tool authorization, event, request-ownership, and resource limits remain enforced.
