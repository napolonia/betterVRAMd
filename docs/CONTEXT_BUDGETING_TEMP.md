# Context Budgeting and History Compaction (TEMP)

**Status:** Deferred task. Captured for later implementation; no runtime behavior is changed by this document.

**Branch:** `vmm-sleep-wake`

## Problem

A multi-round Tool interaction can grow beyond the model's configured context window even when the first inference request fits. One observed failure was a second-round request containing 2,401 tokens against a 2,048-token context. llama.cpp rejected the request with HTTP 400.

The application must prepare and validate every inference request before submitting it to llama.cpp. Increasing `n_ctx` alone is not a sufficient fix: conversation history and Tool output can continue growing, and available memory may constrain context size.

## Intended behavior

Introduce a shared context-preparation/budgeting step in the inference request preparation path. It must run for every inference submission, including subsequent Tool rounds, retries, edits/regenerations where applicable, and ordinary chat requests.

The preparation step must:

1. Determine the effective context window for the selected model/worker from the actual runtime configuration.
2. Count the fully assembled request using the model's real tokenizer and the same chat-template path used for inference. Account for system instructions, message framing/template overhead, tool definitions, Tool-call protocol, multimodal payloads, and other request metadata that consumes context.
3. Reserve capacity for the requested generation (`max_tokens`) and any explicitly configured safety margin. Do not treat the entire context window as available input space.
4. Ensure the final prompt fits before making the llama.cpp request. Never rely on llama.cpp's HTTP 400 response as the normal overflow-control mechanism.
5. Preserve the newest and most relevant context when compaction is required.
6. Avoid destructive edits to persisted conversation history. Compaction applies to the request payload; the database retains the original messages and Tool results.
7. If mandatory content alone cannot fit, fail during preflight with a clear, actionable application error rather than sending an oversized request.

## Context preservation and compaction policy

Preserve, in priority order:

- System instructions and required model/tool protocol definitions.
- The current user request and required current-turn context.
- The active Tool round, including assistant Tool-call messages and their corresponding Tool results.
- The newest completed conversation turns, working backward toward older history.

When the budget is exceeded:

- Remove the oldest complete conversation turns first.
- Keep protocol messages atomic. Never leave a Tool result without its matching assistant Tool call, or retain a Tool call while dropping its required result.
- Do not cut through the active Tool round.
- Consider bounded reduction of older Tool results only when their structure and semantics permit it. Preserve useful result fields and make any truncation explicit to the model.
- Re-tokenize and re-check after each compaction step. Estimates based on character count or average tokens per word are not sufficient.
- If the remaining mandatory/current content still exceeds the budget, stop before inference and report the reason.

The exact policy for reducing a single oversized Tool result, including structured-output handling and per-tool limits, remains an implementation decision to make after inspecting the current Tool-result formats. Do not silently truncate arbitrary JSON or other structured payloads.

## Intended request pipeline

1. Assemble the same logical inference request currently used by the Worker.
2. Resolve the effective context window and generation reservation.
3. Tokenize/count the fully formatted request with the model-compatible tokenizer/template.
4. If it fits, submit it unchanged.
5. If it does not fit, compact oldest eligible history while preserving protocol integrity and the active turn.
6. Re-tokenize and validate the final request.
7. Submit only after the final budget check succeeds.

This is request preparation, not Scheduler policy. Keep the existing ownership boundaries: the Scheduler continues to own automatic sleep/wake decisions, Workers own model inference, and the Manager does not gain automatic lifecycle responsibilities from this work.

## Deferred implementation checkpoints

### C1. Trace current token accounting and request assembly

Locate the existing token-counting implementation, effective context-size source, chat-template application, generation reservation, and all inference submission paths. Establish where the observed 2,401-token request is assembled.

### C2. Trace Tool-result aggregation

Follow Tool outputs from Toolbox completion through Worker continuation and history reconstruction. Identify whether Tool results are duplicated, expanded, or aggregated with prior rounds, and document the actual message shapes.

### C3. Implement shared context preparation

Add the pre-inference budgeting/compaction layer at the narrowest shared point that covers every inference submission. Reuse the model-compatible tokenizer and existing request construction rather than introducing a parallel approximation.

### C4. Add focused regression tests

Cover at minimum:

- A request that fits exactly within its input budget.
- Generation reservation reducing the available input budget.
- Multiple Tool rounds where accumulated Tool results exceed the budget.
- Oldest complete turns removed before newer turns.
- Current user request and active Tool round retained.
- Assistant Tool-call/result pairs kept intact.
- Oversized single Tool result behavior.
- Mandatory content that cannot fit fails before the llama.cpp client is called.
- Persisted conversation history remains unchanged after request compaction.
- Retry/edit/regeneration paths receive the same preflight protection.

### C5. Verify preservation and accounting

Assert token counts against the final formatted request, not an intermediate message list. Test text and multimodal requests separately where their token accounting differs.

### C6. Runtime verification

Run a real multi-round Tool interaction with a deliberately small context window. Confirm that the second and later rounds are compacted before submission, the newest context survives, no context-overflow HTTP 400 occurs, and normal Tool-call behavior remains intact.

## Scope constraints

- Do not implement this as a special case for the second Tool round.
- Do not solve it solely by increasing model context size.
- Do not destructively rewrite conversation records.
- Do not trim current instructions, the current user request, or the active Tool exchange as a first-line response.
- Do not change Scheduler/Manager sleep-wake ownership.
- Keep the work isolated and checkpointed; this is intentionally deferred while other queued work is handled.

## Completion criteria

The task is complete when every inference path performs a final model-compatible token-budget check before llama.cpp submission, overflow is handled by safe request-only compaction or a preflight error, and the focused tests plus a real multi-round Tool test pass.
