# Context Budgeting and History Compaction (TEMP)

**Status:** Deferred task. Captured for later implementation; no runtime behavior is changed by this document.

**Branch:** `vmm-sleep-wake`

## Problem

Context budgeting is needed for the conversation history itself, not only for Tool-call growth. There are two distinct points where the request can exceed the model's usable context:

1. **Initial inference:** the first request must fit the system instructions, the conversation history needed for the reply, the current user message, tool definitions/protocol, and generation reservation. This can overflow before any Tool call has happened.
2. **Continued inference after Tool calls:** each subsequent request must fit the conversation history plus the current interaction, including assistant Tool-call messages and the results returned by Toolbox. Each Tool round can add more content, so the budget must be recalculated before every continuation request.

One observed failure was a second-round request containing 2,401 tokens against a 2,048-token context. llama.cpp rejected the request with HTTP 400. That failure exposed the continued-inference case, but it does not limit the scope of this task to Tool rounds.

Whether the initial-inference path already has sufficient history budgeting is **not yet verified**. It must be inspected and tested explicitly. If it already performs correct model-compatible accounting and safe history compaction, preserve that behavior and add regression coverage; if it does not, bring it under the shared preparation step.

The application must prepare and validate every inference request before submitting it to llama.cpp. Increasing `n_ctx` alone is not a sufficient fix: conversation history and Tool output can continue growing, and available memory may constrain context size.

## Intended behavior

Introduce a shared context-preparation/budgeting step in the inference request preparation path. It must run for **every inference submission**, covering both the initial request and all subsequent requests generated during the same turn. It must also cover retries, edits/regenerations where applicable, and ordinary chat requests.

The two required behaviors are:

### A. Initial inference: history + current request

Before the first model request:

- Account for the relevant conversation history already accumulated in the chat.
- Include the current user message, system instructions, tool definitions/protocol, formatting/template overhead, and any multimodal content.
- If the assembled request exceeds the input budget, compact older eligible history while preserving the current request and required instructions.
- Verify that the final formatted request fits before submitting it to llama.cpp.

This is a first-class requirement even when the chat has no Tool calls. Do not assume it is already handled; C1 and C4 must establish the current behavior and protect it with tests.

### B. Continued inference: history + current turn + new Tool results

Before every model continuation after a Tool response:

- Rebuild/account for the conversation history and the current turn, including assistant Tool-call messages, Tool protocol messages, and all required results returned so far.
- Recalculate the budget because each Tool round may increase the request size.
- Compact the oldest eligible completed history first while keeping the active Tool exchange coherent.
- Verify the newly assembled request again before submitting it to llama.cpp.

This must work across any number of Tool rounds, not as a special case for the second round.

### Shared accounting requirements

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

- Remove the oldest complete conversation turns first, whether preparing the initial request or a later Tool continuation.
- Keep protocol messages atomic. Never leave a Tool result without its matching assistant Tool call, or retain a Tool call while dropping its required result.
- Do not cut through the active Tool round.
- Consider bounded reduction of older Tool results only when their structure and semantics permit it. Preserve useful result fields and make any truncation explicit to the model.
- Re-tokenize and re-check after each compaction step. Estimates based on character count or average tokens per word are not sufficient.
- If the remaining mandatory/current content still exceeds the budget, stop before inference and report the reason.

The exact policy for reducing a single oversized Tool result, including structured-output handling and per-tool limits, remains an implementation decision to make after inspecting the current Tool-result formats. Do not silently truncate arbitrary JSON or other structured payloads.

## Intended request pipeline

Run this pipeline independently for every model request, including the initial inference and every Tool continuation:

1. Assemble the logical request from the conversation history and current-turn state. For a continuation, include all required Tool-call messages and results accumulated so far.
2. Resolve the effective context window and generation reservation.
3. Tokenize/count the fully formatted request with the model-compatible tokenizer/template.
4. If it fits, submit it unchanged.
5. If it does not fit, compact the oldest eligible completed history while preserving the current user request, required instructions, and active Tool exchange.
6. Re-tokenize and validate the final request.
7. Submit only after the final budget check succeeds.

This is request preparation, not Scheduler policy. Keep the existing ownership boundaries: the Scheduler continues to own automatic sleep/wake decisions, Workers own model inference, and the Manager does not gain automatic lifecycle responsibilities from this work.

## Deferred implementation checkpoints

### C1. Trace current token accounting and request assembly

Locate the existing token-counting implementation, effective context-size source, chat-template application, generation reservation, and every inference submission path. Trace both:
- The initial request assembled from existing conversation history plus the current user message.
- Subsequent requests assembled from history plus the active turn and accumulated Tool-call/result messages.

Establish where the observed 2,401-token request is assembled. Determine whether initial-inference history is already budgeted correctly; document the actual behavior rather than assuming it is covered.

### C2. Trace Tool-result aggregation

Follow Tool outputs from Toolbox completion through Worker continuation and history reconstruction. Identify whether Tool results are duplicated, expanded, or aggregated with prior rounds, and document the actual message shapes.

### C3. Implement shared context preparation

Add the pre-inference budgeting/compaction layer at the narrowest shared point that covers every inference submission, including the first request and all subsequent Tool rounds. Reuse the model-compatible tokenizer and existing request construction rather than introducing a parallel approximation.

If C1 confirms that initial inference already has correct budgeting, retain it or consolidate it into the shared path without regressing its behavior. If not, implement the missing initial-history handling as part of this work.

### C4. Add focused regression tests

Cover at minimum:

- Initial inference with short history that fits unchanged.
- Initial inference where accumulated conversation history exceeds the input budget and oldest complete turns are compacted.
- Initial inference where the current user request and required instructions are retained.
- A request that fits exactly within its input budget.
- Generation reservation reducing the available input budget.
- Multiple Tool rounds where accumulated Tool-call/result messages exceed the budget.
- Oldest complete turns removed before newer turns in both initial and continued inference.
- Current user request and active Tool round retained.
- Assistant Tool-call/result pairs kept intact.
- Oversized single Tool result behavior.
- Mandatory content that cannot fit fails before the llama.cpp client is called.
- Persisted conversation history remains unchanged after request compaction.
- Retry/edit/regeneration paths receive the same preflight protection.

### C5. Verify preservation and accounting

Assert token counts against the final formatted request, not an intermediate message list. Test text and multimodal requests separately where their token accounting differs. Verify both the initial request and subsequent Tool continuations use the same effective context and generation-reservation rules.

### C6. Runtime verification

Run:
- A normal chat with substantial existing history and no Tool calls, using a deliberately small context window. Confirm the initial request is compacted before submission and the newest/current context survives.
- A real multi-round Tool interaction with a deliberately small context window. Confirm that the second and later rounds are compacted before submission, the newest context survives, no context-overflow HTTP 400 occurs, and normal Tool-call behavior remains intact.

## Scope constraints

- Do not implement this as a special case for the second Tool round.
- Do not assume initial-inference history budgeting is already correct; verify it and retain/regress-test it if it is.
- Do not solve it solely by increasing model context size.
- Do not destructively rewrite conversation records.
- Do not trim current instructions, the current user request, or the active Tool exchange as a first-line response.
- Do not change Scheduler/Manager sleep-wake ownership.
- Keep the work isolated and checkpointed; this is intentionally deferred while other queued work is handled.

## Completion criteria

The task is complete when every inference path, from the first request through every subsequent Tool continuation, performs a final model-compatible token-budget check before llama.cpp submission. Oversized requests are handled by safe request-only compaction or a preflight error, and focused tests plus runtime tests for both initial-history and multi-round Tool scenarios pass.
