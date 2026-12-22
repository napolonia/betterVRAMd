# Context Budgeting and History Compaction (TEMP)

**Status:** Historical investigation and early task notes. The active implementation plan is now [P8.5 Context Budgeting and Request-Only Compaction](CONTEXT_P8_5_BUDGETING_COMPACTION_SLICE_TEMP.md); this document retains the P8.1/P8.2 source findings and earlier requirements that informed that slice.

**Branch:** `vmm-sleep-wake`

**Architecture design:** [Context Management Architecture (TEMP)](CONTEXT_MANAGEMENT_ARCHITECTURE_TEMP.md) defines the proposed standalone subsystem, its responsibilities, context strategies, Tool-continuation invariants, summary lifecycle, and deferred design decisions. This document remains the focused budgeting/compaction implementation plan.

## Problem

Context budgeting is needed for the conversation history itself, not only for Tool-call growth. There are two distinct points where the request can exceed the model's usable context:

1. **Initial inference:** the first request must fit the system instructions, the conversation history needed for the reply, the current user message, tool definitions/protocol, and generation reservation. This can overflow before any Tool call has happened.
2. **Assistant continuation after a Tool call:** while producing one assistant response, the model may be thinking/reasoning, emit a Tool call, pause while Toolbox executes it, and then resume the same pending assistant response once the Tool result is available. The resumed model inference must account for the conversation history plus the current assistant turn, including the Tool-call messages and returned results. Each Tool round can add more content, so the budget must be recalculated before the model resumes.

The second case is a continuation of the same pending assistant turn from the user's perspective. Internally, resuming generation after a Tool result may involve another model inference/request, but it is not a new user message or a new chat turn. The implementation must follow the actual Worker/tool-continuation flow rather than assume that the model's thinking is one uninterrupted inference call.

One observed failure was a resumed inference after a Tool round containing 2,401 tokens against a 2,048-token context. llama.cpp rejected the request with HTTP 400. That failure exposed the continuation case, but it does not limit the scope of this task to Tool rounds.

Whether the initial-inference path already has sufficient history budgeting is **not yet verified**. It must be inspected and tested explicitly. If it already performs correct model-compatible accounting and safe history compaction, preserve that behavior and add regression coverage; if it does not, bring it under the shared preparation step.

The application must prepare and validate every model inference submission before sending it to llama.cpp. Increasing `n_ctx` alone is not a sufficient fix: conversation history and Tool output can continue growing, and available memory may constrain context size.

## Intended behavior

Introduce a shared context-preparation/budgeting step in the inference request preparation path. It must run for **every model inference submission**, covering the initial request and every resume of the same pending assistant turn after Tool execution. It must also cover retries, edits/regenerations where applicable, and ordinary chat requests.

The two required behaviors are:

### A. Initial inference: history + current user request

Before the first model inference:

- Account for the relevant conversation history already accumulated in the chat.
- Include the current user message, system instructions, tool definitions/protocol, formatting/template overhead, and any multimodal content.
- If the assembled request exceeds the input budget, compact older eligible history while preserving the current request and required instructions.
- Verify that the final formatted request fits before submitting it to llama.cpp.

This is a first-class requirement even when the chat has no Tool calls. Do not assume it is already handled; C1 and C4 must establish the current behavior and protect it with tests.

### B. Resume after Tool execution: history + pending assistant turn + Tool results

When the model emits a Tool call during its response:

- Treat the Tool call as a pause in the pending assistant turn while Toolbox executes the requested action.
- When the Tool result is available and the model is resumed, rebuild/account for the conversation history and that same pending assistant turn, including assistant Tool-call messages, Tool protocol messages, and all required results returned so far.
- Recalculate the budget before every resume because each Tool round may increase the request size.
- Compact the oldest eligible completed history first while keeping the active assistant/Tool exchange coherent.
- Verify the newly assembled request again before submitting it to llama.cpp.

This must work across any number of Tool-call/pause/result/resume cycles. Do not model each resume as a new user turn, and do not implement this as a special case for the second Tool round.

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
- The active assistant turn, including its Tool-call messages and corresponding Tool results.
- The newest completed conversation turns, working backward toward older history.

When the budget is exceeded:

- Remove the oldest complete conversation turns first, whether preparing the initial request or resuming after a Tool result.
- Keep protocol messages atomic. Never leave a Tool result without its matching assistant Tool call, or retain a Tool call while dropping its required result.
- Do not cut through the active assistant/Tool exchange.
- Consider bounded reduction of older Tool results only when their structure and semantics permit it. Preserve useful result fields and make any truncation explicit to the model.
- Re-tokenize and re-check after each compaction step. Estimates based on character count or average tokens per word are not sufficient.
- If the remaining mandatory/current content still exceeds the budget, stop before inference and report the reason.

The exact policy for reducing a single oversized Tool result, including structured-output handling and per-tool limits, remains an implementation decision to make after inspecting the current Tool-result formats. Do not silently truncate arbitrary JSON or other structured payloads.

## Intended request pipeline

Run this pipeline independently before every model inference submission, including the initial inference and each resume after Tool execution:

1. Assemble the logical request from the conversation history and current assistant-turn state. For a resumed turn, include all required Tool-call messages and results accumulated so far.
2. Resolve the effective context window and generation reservation.
3. Tokenize/count the fully formatted request with the model-compatible tokenizer/template.
4. If it fits, submit it unchanged.
5. If it does not fit, compact the oldest eligible completed history while preserving the current user request, required instructions, and active assistant/Tool exchange.
6. Re-tokenize and validate the final request.
7. Submit only after the final budget check succeeds.

This is request preparation, not Scheduler policy. Keep the existing ownership boundaries: the Scheduler continues to own automatic sleep/wake decisions, Workers own model inference, and the Manager does not gain automatic lifecycle responsibilities from this work.

## Deferred implementation checkpoints

### C1. Trace current token accounting and request assembly

Locate the existing token-counting implementation, effective context-size source, chat-template application, generation reservation, and every model inference submission path. Trace both:
- The initial request assembled from existing conversation history plus the current user message.
- Resumed inference requests assembled from history plus the pending assistant turn and accumulated Tool-call/result messages.

Establish where the observed 2,401-token resumed request is assembled. Determine whether initial-inference history is already budgeted correctly; document the actual behavior rather than assuming it is covered. Trace how the Worker pauses/resumes the pending assistant turn around Tool execution.

### C2. Trace Tool-result aggregation

Follow Tool outputs from Toolbox completion through Worker continuation and history reconstruction. Identify whether Tool results are duplicated, expanded, or aggregated with prior rounds, and document the actual message shapes and how they are attached to the pending assistant turn.

### C3. Implement shared context preparation

Add the pre-inference budgeting/compaction layer at the narrowest shared point that covers every model inference submission, including the first request and all resumes after Tool execution. Reuse the model-compatible tokenizer and existing request construction rather than introducing a parallel approximation.

If C1 confirms that initial inference already has correct budgeting, retain it or consolidate it into the shared path without regressing its behavior. If not, implement the missing initial-history handling as part of this work.

### C4. Add focused regression tests

Cover at minimum:

- Initial inference with short history that fits unchanged.
- Initial inference where accumulated conversation history exceeds the input budget and oldest complete turns are compacted.
- Initial inference where the current user request and required instructions are retained.
- A request that fits exactly within its input budget.
- Generation reservation reducing the available input budget.
- A Tool call pauses the pending assistant turn, and the turn resumes with the corresponding Tool result.
- Multiple Tool-call/pause/result/resume cycles where accumulated Tool-call/result messages exceed the budget.
- Oldest complete turns removed before newer turns in both initial and resumed inference.
- Current user request and active assistant/Tool exchange retained.
- Assistant Tool-call/result pairs kept intact.
- Oversized single Tool result behavior.
- Mandatory content that cannot fit fails before the llama.cpp client is called.
- Persisted conversation history remains unchanged after request compaction.
- Retry/edit/regeneration paths receive the same preflight protection.

### C5. Verify preservation and accounting

Assert token counts against the final formatted request, not an intermediate message list. Test text and multimodal requests separately where their token accounting differs. Verify both the initial request and resumed inference after Tool execution use the same effective context and generation-reservation rules.

### C6. Runtime verification

Run:
- A normal chat with substantial existing history and no Tool calls, using a deliberately small context window. Confirm the initial request is compacted before submission and the newest/current context survives.
- A real multi-round Tool interaction with a deliberately small context window. Confirm each resume after a Tool result is budgeted and compacted before submission as needed, the pending assistant turn continues correctly, the newest context survives, no context-overflow HTTP 400 occurs, and normal Tool-call behavior remains intact.

## Scope constraints

- Do not implement this as a special case for the second Tool round.
- Do not assume initial-inference history budgeting is already correct; verify it and retain/regress-test it if it is.
- Treat Tool execution as a pause/resume within the pending assistant turn, not as a new user turn.
- Do not solve it solely by increasing model context size.
- Do not destructively rewrite conversation records.
- Do not trim current instructions, the current user request, or the active assistant/Tool exchange as a first-line response.
- Do not change Scheduler/Manager sleep-wake ownership.
- Keep the work isolated and checkpointed; this is intentionally deferred while other queued work is handled.

## Completion criteria

The task is complete when every model inference submission, from the first request through every resume after Tool execution, performs a final model-compatible token-budget check before llama.cpp submission. Oversized requests are handled by safe request-only compaction or a preflight error, and focused tests plus runtime tests for both initial-history and Tool pause/resume scenarios pass.


---

## P8.1 Investigation Findings (2026-12-21)

**Investigation scope:** read-only inspection of the two Context Management temporary documents and the current `vmm-sleep-wake` source. No production code was changed. No tests, builds, model loads, inference, benchmarks, or hardware checks were run.

**Inspected revision:** `fea40990c20d6061c9f86ea1c013d50ab4388051`.

### 1. Executive finding

There are two materially different chat inference paths:

1. **Legacy/direct backend chat generation** reaches `LlamaCppBackend.generate_messages()`. This path already performs model-template-based token accounting and removes oldest complete turns when necessary.
2. **Persistent queued chat** is marked `native_model_turn=True`. Manager sends the structured messages and Tool definitions to the selected Worker through `run_model_turn()`. It does not call `generate_messages()`. The Python-side template/tokenize/compaction loop therefore does not protect the normal persistent-chat native-turn path.

The implementation inside the custom llama.cpp Worker executable that handles a native logical turn is not present in this repository. The Python source establishes the IPC boundary and event/result flow, but cannot establish whether the executable independently formats, counts, or budgets every internal inference submission. This is an unresolved investigation dependency, not evidence that the executable has no safeguards.

### 2. Initial request assembly

Persistent chat request preparation currently spans these layers:

- `BetterVRAMdAPI._prepare_queued_conversation_context()` reloads the conversation, resolves the selected user-message context and image context, retrieves the selected messages from the database, resolves attachments/documents, and reconstructs structured messages.
- Persisted assistant Tool-protocol messages and the transient server-owned Tool-protocol tail are added to the structured request. This is reconstruction/selection, not token-budget compaction.
- `_run_queued_stream()` marks persistent queued chats as native Worker turns.
- `InferenceScheduler.submit()` validates and preserves structured message data, Tool definitions, generation options, and the native-turn marker. It does not count tokens or compact history.
- `VRAMDManager._execute_inference()` dispatches native requests to `worker.run_model_turn()`, passing structured messages, Tools, and generation options. The native branch does not invoke `backend.generate_messages()`.

The selected context is not necessarily the entire canonical conversation: the API uses the supplied context-message selection and image-context selection. Any future Context Management boundary must receive the intended reconstructed context without taking over database selection or silently broadening it.

Relevant source:
- `vramd/api/server.py`: `_prepare_queued_conversation_context()`, `_refresh_streamed_conversation_messages()`, and `_run_queued_stream()`.
- `vramd/core/scheduler.py`: `InferenceRequest` and `InferenceScheduler.submit()`.
- `vramd/core/manager.py`: `VRAMDManager._execute_inference()`.

### 3. Existing token accounting

#### 3.1 Text chat through `generate_messages()`

The legacy/direct backend path in `vramd/inference/llama_cpp.py`:

- Normalizes chat messages and validates structured Tool-call/result history.
- Converts Tool protocol history through the selected protocol adapter.
- Separates system/developer messages from conversation turns.
- Builds a candidate request from system/developer messages and the remaining turns.
- Calls `/apply-template` with the candidate messages, Tool definitions, and relevant template options.
- Calls `/tokenize` on the rendered prompt with special-token handling enabled.
- Accepts the request when `len(tokens) + max_tokens <= self.config.context_size`.
- Otherwise removes the oldest complete turn and repeats template application and tokenization.
- Fails if the system instructions and latest user turn still do not fit.

This is genuine tokenizer/template-aware accounting for that text path. It does not destructively modify the database conversation. The output reservation is `max_tokens`; no additional context safety margin was found in this check.

#### 3.2 Paths not covered by that loop

- **Native Worker turns:** bypass `generate_messages()`; Python-side preflight is not established.
- **Image-bearing messages:** `generate_messages()` diverts these to `_generate_multimodal_messages()` before entering the text budgeting loop. That method validates and converts image inputs and submits chat completion, but does not perform the same local rendered-prompt token preflight.
- **Plain completion:** `generate()` validates `max_tokens` against the configured context size but does not tokenize and budget the prompt before submission.

Consequently, the existing budgeting behavior must not be described as universal coverage of all chat submissions.

#### 3.3 Context capacity and generation reservation

The configuration has a `context_size` setting (default 2048). The Worker launch command receives the configured context size, and model-specific Worker runtime configuration is used in lifecycle/model-load paths. In the legacy text-chat budget check, however, the comparison is against the backend instance's `self.config.context_size`.

The generation reservation currently identified in the legacy text-chat check is `max_tokens`. Reasoning-budget assignment is a separate generation-option concern; it is not an additional input-context reservation in this comparison.

#### 3.4 Usage accounting is not preflight

The backend parses prompt/completion/reasoning usage reported after generation. Native Manager execution reads usage from the completed Worker response. Where completion or reasoning usage is absent, Manager may count generated text with `count_text_tokens()`. That helper tokenizes generated text only; it is not a full-request preflight mechanism. Native prompt usage is accepted from Worker usage when valid, otherwise it remains unavailable.

### 4. Native Tool-call/result/resume flow

For persistent native Worker turns, one logical turn remains inside `run_model_turn()` while Tool execution is coordinated by the API:

1. Worker emits a Tool-call event over IPC.
2. The API stream-consumer thread receives the event. The IPC reader callback itself only queues events.
3. `_handle_native_worker_tool_call()` validates the event and dispatches the action through the existing Toolbox path.
4. For a completed/failed outcome, the API serializes the result and delivers it through `_live_worker_turns.deliver_tool_result()`. The registered callback ultimately invokes the Worker/Backend `submit_tool_result()` path.
5. The Worker remains the owner of the pending model turn and its continuation.

The API also records exact assistant Tool-call/result pairs in the request-scoped `completed_tool_protocol_messages` accumulator. Pending approval calls are tracked separately and completed when the approval continuation resolves. These messages are transient inference context while the turn runs; they are attached to the durable assistant response's Tool-protocol metadata when the turn is persisted.

**Important boundary:** the Python repository does not show how the native Worker rebuilds and submits its next internal model prompt after receiving a Tool result. Therefore it cannot yet establish whether every internal resume re-renders, re-tokenizes, or compacts the accumulated active-turn context. That is the most important unresolved part of P8.1 and must be investigated against the actual Worker implementation or its documented IPC contract.

### 5. Multiple Tool rounds and alternate continuation path

There is also a Python/API-managed `_run_chat_tool_loop()` path:

- It appends an assistant Tool-call message and corresponding Tool result messages to a working message list.
- It stores the protocol tail separately from the canonical persisted conversation.
- It submits a follow-up streamed request with the accumulated messages and a fresh Tool catalog.
- It aggregates usage across the separate inference requests.
- It has explicit bounded Tool-round/call/result-transfer limits (including a default maximum of four dispatched rounds).

This path re-enters normal queued request submission for each follow-up. It is not the same mechanism as the persistent native Worker turn, which resumes inside one Worker-owned logical turn. The two paths must not be conflated when designing shared context preparation.

Tool-result transfer limits are byte-based controls, not token budgeting. In the API-managed loop, oversized outcomes can be replaced by an explicit omitted/error representation. That is not a general structured-result compaction policy and must not be repurposed as arbitrary truncation. The native Tool-result delivery path has its own serialization/delivery flow.

### 6. Approval pause and resume

When a native Tool call requires approval, the API stores a continuation snapshot containing the current messages, pending call/outcome identity, model/options, conversation context, Tool-round state, and usage/transfer counters. The model-turn lease is retained while approval is pending.

On approval, `claim_chat_continuation()` validates the saved call and Tool event, reconstructs the assistant Tool-call message and correlated Tool result, restores the protocol tail, and dispatches the continuation stream using the saved model/options/context.

This is a continuation of the pending assistant operation, not a new user-authored turn. Any context-preparation contract must preserve that distinction and protect the pending call/result relationship.

### 7. Retry, regenerate, and edit paths

- `VRAMDManager.retry_request()` copies the prior request's structured messages (or reconstructs them from ordinary messages), generation options, and Tools into a new Scheduler request.
- The streaming API retry path can use the in-memory Scheduler request or reconstruct the original selected conversation context from persisted retry metadata when the original request is no longer in Scheduler history.
- `_fresh_retry_conversation_context()` deliberately removes continuation-only Tool protocol state for a fresh regeneration, so the new attempt does not inherit the previous answer's active Tool exchange.
- Before queued persistent inference, the normal conversation-preparation callback reloads the selected canonical conversation messages and reconstructs the request context.
- Editing a user message updates the conversation through the database edit operation; branch operations create a separate conversation branch for edit/assistant regeneration. These are new inference submissions and should receive the same preflight as an ordinary initial request.

These paths differ in how their input is reconstructed, but persistent chat requests ultimately use the native Worker-turn dispatch. They therefore share the same unresolved native Worker preflight gap. A shared Context Management boundary must be applied to the final request representation after the retry/edit/branch context has been reconstructed, rather than relying on whichever earlier path happened to create it.

### 8. Architectural implications

1. **A Manager-only preflight immediately before `run_model_turn()` would cover only the initial native prompt.** It would not, by itself, cover internal Worker inference submissions after Tool results. The actual native Worker continuation boundary must be included in the eventual contract.
2. **The existing `generate_messages()` loop is useful behavior to preserve, not a universal subsystem.** Its template/tokenize implementation may be reusable for accounting, but its current call-site coverage is incomplete.
3. **Multimodal accounting needs an explicit guarantee.** The current Python image path does not use the same local preflight. Exact accounting versus a documented backend estimate/safety policy remains open.
4. **Context Management should receive reconstructed structured context, not own reconstruction.** API/database selection, attachment resolution, Scheduler admission, Worker execution, and Toolbox dispatch should retain their current owners.
5. **The active Tool exchange must be supplied at each actual inference submission.** In the native path, the Worker owns the in-flight call/result state; the API's persistence accumulator is not automatically proof that the Worker prompt builder uses the same representation.
6. **Tool transfer byte limits and context token limits are separate controls.** A transfer-limit placeholder is not a safe general-purpose method for compacting structured Tool output.
7. **Post-generation usage metrics cannot substitute for preflight.** They are useful for diagnostics and calibration, but overflow prevention must happen before the model submission.
8. **Canonical history remains intact.** The existing transient protocol tail and request-scoped reconstructed messages provide a useful separation, but compaction must remain request-only and must not mutate persisted messages or their Tool protocol metadata.

### 9. Remaining investigation dependencies before implementation design

- Inspect the custom llama.cpp Worker implementation that receives `run_model_turn` and `submit_tool_result`, or obtain its exact source/revision and trace its per-round prompt construction.
- Establish whether native Worker internal submissions use the same chat-template and tokenizer behavior as `/apply-template` and `/tokenize`.
- Establish how native Worker context capacity is resolved at runtime and whether usage/diagnostic events expose per-round prompt token counts.
- Trace multimodal handling inside native Worker turns, including how image payload cost is represented.
- Confirm whether the Worker has internal context trimming, and if so, its preservation and Tool-protocol semantics.

**P8.1 conclusion:** request assembly and ownership are now traced through the Python repository. Existing exact preflight is confirmed for the legacy text-chat backend path only. The normal persistent-chat path and its internal Tool resumes cross into the custom Worker executable, whose internal request-preparation behavior remains unverified. No implementation change should be selected until that boundary is understood.

## P8.2 — Native Worker and llama.cpp Context Lifecycle Investigation

The next work is an investigation-only slice: [P8.2 Native Worker and llama.cpp Context Lifecycle Investigation](CONTEXT_P8_2_NATIVE_WORKER_INVESTIGATION_SLICE_TEMP.md).

P8.1 traced the Python-side request assembly and IPC flow, but the custom native Worker implementation remains the critical unknown. P8.2 must identify its exact source/build revision and trace the model's initial prompt, Tool-call pause, Tool-result delivery, and every resumed inference stage through the actual llama.cpp integration.

The user-observed behavior to explain is one assistant turn that begins thinking, emits a Tool call, waits for the result, resumes thinking with the result, and then answers normally. The investigation must establish what is retained or reconstructed between stages, including prompt/template/tokenizer behavior, context capacity and generation reservation, KV-cache reuse/invalidation, overflow/trimming, multimodal inputs, and isolation when one Worker serves multiple conversations.

Conversation and message IDs already exist and should be reused when investigating derived-context source coverage. Determine whether a per-conversation watermark is sufficient or whether edits, deletions, and branches require diff/change tracking. Do not design the storage schema yet.

**No implementation strategy is authorized until P8.2 findings are reviewed.** In particular, do not choose between Tool-result summarization, reserving additional context for results, or another strategy before understanding the native Worker/llama.cpp continuation behavior. P8.2 is read-only source investigation and documentation only; the existing no-tests/builds/model-loads/inference/benchmark/GPU/hardware-check restriction remains in force.

### P8.2 source investigation — preliminary findings (2026-12-21)

**Source reviewed:** [napolonia/llama.cpp, `bettervramd-vmm`](https://github.com/napolonia/llama.cpp/tree/bettervramd-vmm), HEAD `4ca27e05cfe2c465b538eda14729f64eeded150c`. These are source findings for that revision, not yet confirmation of the locally built executable.

#### A. Native Tool continuation is a sequence of fresh chat-completion requests

The C++ `server_ipc_context::dispatch_model_turn()` owns a local message array for the logical turn. For each stage it:

1. Copies the current message array into the generation payload.
2. Calls the internal `/v1/chat/completions` route and consumes its stream.
3. Collects the completed Tool-call batch.
4. Appends an assistant message containing the round's text content and Tool calls.
5. Waits for the correlated Tool results.
6. Appends the Tool result messages and loops to another chat-completion request.

Therefore, the Tool pause is not a continuation of the same active generation call. Each resume creates a new chat-completion task from the updated message array, while the Worker retains the logical assistant turn and its Tool-call/result coordination state. This directly explains how the model can resume thinking after the Tool result.

#### B. Separate reasoning-channel output is not carried into the next stage's message array

The SSE accumulator turns `reasoning_content` / `reasoning` / `thinking` deltas into `reasoning_delta` events. In `dispatch_model_turn()`, only `text_delta` is appended to `round_text`. When the Tool-call assistant message is added to the next request, its `content` is built from `round_text` and the Tool calls; the separate reasoning-channel text is not added as `reasoning_content`.

For templates that emit reasoning through the separate channel, the previous reasoning is streamed to the UI and counted for usage/budgeting, but is not explicitly replayed in the next prompt. The resumed stage receives the conversation history, assistant Tool call and Tool result, then performs a new inference stage. This distinction should be preserved in the design: logical turn continuity does not imply preservation of the model's previous private reasoning text or latent generation state.

#### C. Token/template processing occurs again for every stage

The native dispatcher calls the internal chat-completion route for every stage. That route parses the OpenAI-compatible chat request, applies the loaded model's chat template (including Tool definitions and template kwargs), and tokenizes the rendered prompt before queuing the inference task. For multimodal input, the MTMD prompt processor constructs the model-specific text/media token representation.

Thus every Tool resume is re-templated and re-tokenized from the full current message array. The native dispatcher itself does not call the Python backend's `generate_messages()` preflight.

#### D. Logical-turn output budgets are shared, but context headroom is not pre-reserved

The native dispatcher carries `remaining_max_tokens` and `remaining_reasoning_budget` across rounds, decrementing them using each round's reported usage. Prompt/completion/reasoning usage is aggregated across the logical turn.

The llama.cpp server derives the per-slot context from the loaded llama context, optionally capped by `--kv-unified-per-slot` and model training context. Before inference, it rejects a prompt whose token representation exceeds the slot context. However, the inspected native path does not check `prompt_tokens + remaining_max_tokens <= n_ctx_slot` before starting a stage. With context shifting disabled (the llama.cpp default, and the betterVRAMd command does not enable it), generation stops when the context is exhausted. An oversized next prompt is rejected rather than compacted by this native Tool loop.

This means the existing turn-wide output budget is not equivalent to reserving enough context for the next assistant response after a Tool result.

#### E. KV reuse is opportunistic prefix reuse, not a continuous turn session

The server's prompt caching is enabled by default (`cache_prompt=true`, `cache_ram_mib=8192` in the inspected source). For a new task, the slot compares the previous prompt representation with the new prompt and reuses the common token prefix; saved context checkpoints can restore matching llama sequence state. The default `n_cache_reuse=0` means the separate non-contiguous cache-reuse mechanism is not enabled.

This is KV/context-state reuse between separate requests, not an uninterrupted generation session and not a durable per-conversation context store. Reuse depends on the new rendered/tokenized prompt sharing an identical prefix with cached slot state. The Worker still reconstructs the complete message array and applies the template/tokenizer for each stage.

#### F. Multimodal representation has distinct token and position counts

The MTMD path converts image/audio chunks into `server_tokens` entries represented by `LLAMA_TOKEN_NULL` placeholders, with one entry per `mtmd_input_chunk_get_n_tokens()`. The same structure separately calculates llama context positions using `mtmd_input_chunk_get_n_pos()`; the source explicitly notes that media token count and position count need not be one-to-one (for example, M-RoPE).

The current `server_task::n_tokens()` returns `tokens.size()`, and the prompt-size guard compares that count with the slot context. The exact implications of token-entry count versus context-position count for every supported multimodal model remain to be verified. When MTMD is active, llama.cpp explicitly disables context shifting and `n_cache_reuse`; prompt-cache behavior for media chunks is based on the media-aware token representation and chunk identity.

#### G. Existing conversation/message IDs are not currently passed in the native Worker payload

The Manager currently sends the native Worker payload with `turn_id`, `messages`, `tools`, and `generation`. It does not include `conversation_id` or canonical message IDs. The C++ IPC dispatcher keys pending Tool coordination by `turn_id`, and keeps each active turn's message array local to its dispatcher.

The existing database IDs remain the correct basis for derived-context coverage, as already decided. However, if Worker-owned Context Management needs to load/update a conversation-specific derived context, the current IPC contract does not yet provide the conversation identity or source-message watermark. This is an integration-contract gap to resolve after the remaining lifecycle investigation, not a reason to create new IDs.

#### H. Source/build identity is a blocking verification dependency

The latest llama.cpp build milestone explicitly recorded in betterVRAMd's development status is commit `cab85e9d5360fb712ce334092cb4c9190f03f35f` (2026-12-06). The same status records that the local `~/llama.cpp` checkout was later fast-forwarded to `ec3cab9ef7902a0f9dea320bcfec418ba2d317a7` on 2026-12-08, but does not record a subsequent native Worker build. Both revisions predate the native `model_turn` dispatcher and correlated Tool-result loop, which were added on 2026-12-17 (notably `86ab6ea5`, with preceding pending-turn IPC and SSE accumulator commits).

The current public `bettervramd-vmm` branch contains that implementation at HEAD `4ca27e05cfe2c465b538eda14729f64eeded150c`, but the exact local checkout and executable build revision are not established. Therefore the source findings above must be checked against the actual local build before being treated as definitive runtime behavior.

#### Remaining P8.2 investigation items

- Confirm the exact local `~/llama.cpp` HEAD, dirty state, and `build-cuda/bin/llama-server` build identity.
- Verify that the running executable includes the native model-turn dispatcher and corresponds to the source revision being inspected.
- Finish tracing per-conversation isolation under concurrent/interleaved logical turns and the configured slot count.
- Establish exact media position accounting and prompt-cache behavior for the actual multimodal model path.
- Inspect edit/delete/branch history semantics to determine whether message-ID watermarks alone cover derived-context invalidation.
- After source/build alignment, identify the narrowest Worker-owned context-preparation boundary. Do not choose a Tool-result summarization or reservation strategy yet.

No production code was changed. No tests, builds, model loads, inference, benchmarks, GPU queries, or hardware checks were run.
