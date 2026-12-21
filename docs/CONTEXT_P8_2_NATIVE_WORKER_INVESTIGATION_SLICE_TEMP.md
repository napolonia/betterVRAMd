# P8.2 — Native Worker and llama.cpp Context Lifecycle Investigation (SLICE TEMP)

**Status:** In progress. Fork source review underway; exact commit used for the currently built local executable is not yet recorded. No implementation decisions or production changes are authorized by this slice.

**Priority:** P8 — Conversation context management and history compaction  
**Branch:** `vmm-sleep-wake`  
**Architecture:** [Context Management Architecture (TEMP)](CONTEXT_MANAGEMENT_ARCHITECTURE_TEMP.md)  
**Investigation record:** [Context Budgeting and History Compaction (TEMP)](CONTEXT_BUDGETING_TEMP.md)

## 1. Objective

Trace one complete native Worker assistant turn through the actual llama.cpp implementation, from the initial prompt through one or more Tool-call/result/resume cycles to the final assistant answer.

The investigation must establish what context the model receives at each inference stage, how the Worker and llama.cpp preserve or reconstruct that context, and what happens to tokenizer/template accounting and KV-cache state when a Tool result is submitted.

**Do not design or implement Context Management yet.** The purpose of this slice is to replace assumptions with source-backed findings and identify the correct integration boundary.

## 2. Observed behavior to explain

The user observed a model:

1. Receiving context and beginning to think.
2. Emitting a Tool call while thinking.
3. Pausing while the Tool executes.
4. Receiving the Tool result.
5. Continuing to think with that result available.
6. Producing a normal final answer.

Treat this as one logical assistant turn containing multiple inference stages, not as separate user turns. The investigation must explain the actual implementation behind this behavior. In particular, do not assume that internal reasoning tokens or the previous prompt are retained in a particular form merely because the conversation appears continuous.

## 3. Fixed architectural direction

These are established project decisions, not questions for this slice to reopen:

- Context Management is owned/orchestrated inside the Worker boundary because the Worker represents the selected model at runtime.
- A Worker may serve multiple conversations. Each conversation must have isolated working context; no cross-chat leakage.
- Context Management must prepare context before the initial inference and again after every Tool result, before resumed inference.
- Worker owns the model-turn and Tool-wait orchestration. Toolbox executes Tools but does not prepare or budget model context.
- Scheduler retains automatic sleep/wake ownership. Manager, Scheduler, Worker, and Toolbox responsibilities must not be reassigned by this investigation.
- Canonical conversation history remains authoritative and must not be destructively compacted.
- Derived summary/context state, if persisted, belongs in a separate storage contract rather than the canonical messages/Tool-event history.
- Conversation and message IDs already exist. Reuse those identities to track source coverage and changes; do not introduce a parallel identity scheme.
- The exact summary or Tool-result reduction strategy is deliberately undecided until native inference behavior is understood.

## 4. Investigation scope

### 4.1 Locate and identify the actual native Worker implementation

- Identify the executable or source repository that implements the Worker receiving `run_model_turn` and `submit_tool_result`.
- Establish the exact source revision/build identity used by this project, including how the executable is selected or bundled.
- Determine whether source is available in this repository, a sibling/local checkout, a submodule, a downloaded build, or an external dependency.
- If only a binary is available, identify its provenance and the strongest available way to inspect or correlate it with source. Do not infer internals from the Python IPC client alone.

### 4.2 Trace the complete native Tool cycle

Follow the actual code and data structures for:

- Initial model-turn submission.
- Prompt/message construction and chat-template application.
- Tokenization and prompt-token accounting.
- Generation until a Tool call is emitted.
- How generation pauses and what state is retained.
- Toolbox execution and result delivery through `submit_tool_result`.
- How the next inference stage is assembled and submitted.
- Repeated Tool-call/result/resume cycles within the same logical assistant turn.
- Final assistant response and turn completion.

Record the concrete message sequence and ownership of each piece of state. Establish whether the next inference receives the full reconstructed message history, an incremental suffix, or another representation.

### 4.3 Understand llama.cpp context and KV-cache behavior

Inspect the exact llama.cpp revision and integration used by the Worker. Establish:

- Whether each Tool resume creates a fresh completion/chat request or continues an existing generation/session.
- Whether the prior prompt and generated assistant Tool-call tokens remain in the active context.
- Whether the Tool result is appended to an existing context, causes prompt reconstruction, or triggers another mechanism.
- How KV-cache state is retained, reused, shifted, cleared, or invalidated across Tool pauses and resumed inference.
- What happens when prompt content changes between stages.
- Whether cache reuse depends on exact token-prefix matching or other conditions.
- Whether the Worker has its own context trimming, context shifting, or overflow handling.
- Whether those behaviors preserve assistant Tool calls and their corresponding results atomically.

Do not assume llama.cpp's generic server behavior is identical to the custom Worker integration. Trace the actual path and exact revision.

### 4.4 Establish model-compatible accounting at every inference stage

For the initial prompt and every Tool resume, identify:

- The exact chat-template path and template options.
- The tokenizer path and special-token handling.
- Whether Tool definitions and protocol framing are included in token counts.
- How effective `n_ctx` / context capacity is obtained for the loaded model and runtime.
- How requested generation capacity is reserved.
- Whether prompt token counts are checked before submission or only reported afterward.
- Whether usage/diagnostic events expose per-stage prompt and completion counts.
- What happens when the request exceeds the available context.

Distinguish exact preflight accounting from estimates, post-generation usage, and backend overflow rejection.

### 4.5 Multimodal context

Trace image-bearing native Worker turns far enough to establish:

- How image payloads enter the prompt/context.
- Whether the same template/tokenizer accounting covers multimodal inputs.
- How image or other modality token/context cost is measured or estimated.
- Whether Tool resumes preserve/reconstruct multimodal inputs or cached representations.
- Which parts of multimodal accounting are exact, approximate, or unavailable.

Do not expand this into a general multimodal redesign. Record the actual guarantees and gaps.

### 4.6 Multiple conversations served by one Worker

Establish how the native Worker associates active model-turn state, prompt/KV state, Tool waits, and resumed inference with a conversation/request.

- Identify the conversation/request identifiers carried across IPC.
- Determine whether sessions or KV caches are shared, isolated, or serialized.
- Confirm how concurrent or interleaved conversations are prevented from sharing context accidentally.
- Identify what state is discarded or retained when a turn completes.

This is an investigation of the existing implementation, not permission to change concurrency policy.

### 4.7 Derived context tracking implications

Use existing conversation and message IDs as the basis for investigating persistent derived context tracking.

Determine whether a per-conversation source watermark is sufficient, or whether edits, deletions, branches, and non-linear message histories require a diff/change record or multiple covered ranges.

Specifically inspect:

- How edits affect message identity and ordering.
- How deletion and branch operations affect the source history.
- Whether message IDs alone express coverage when history can be revised.
- What source watermark or coverage metadata would let a derived summary be invalidated or rebuilt without modifying canonical history.

Do not finalize a database schema in this slice. The goal is to establish the history-change semantics the later schema must support.

## 5. Required investigation outputs

Record source-backed answers, with file paths, symbols, and relevant upstream revision references, for:

1. Worker executable/source identity and exact llama.cpp revision.
2. Initial prompt construction and submission.
3. Tool-call pause state and result-delivery mechanism.
4. Resumed prompt construction for the first and subsequent Tool results.
5. Template/tokenizer/accounting behavior at every stage.
6. KV-cache/context retention and invalidation behavior.
7. Native context overflow/trimming behavior and Tool-protocol safety.
8. Multimodal context/accounting behavior.
9. Per-conversation isolation when a Worker serves multiple chats.
10. Message-ID/source-coverage implications for derived summaries.
11. The actual narrowest boundary at which Worker-owned Context Management could prepare every inference stage.

For each finding, distinguish:
- Confirmed by source.
- Confirmed only by existing documentation or IPC contract.
- Inferred but not yet verified.
- Unknown because required source/build artifacts are unavailable.

## 6. Explicit non-goals

This slice must not:

- Implement Context Management or modify production code.
- Choose between summarizing Tool results, reserving room for them, or another reduction strategy.
- Design or migrate the derived-context database table.
- Implement summaries, summarization prompts, message compaction, or Tool-result truncation.
- Change the Worker/Manager/Scheduler/Toolbox ownership boundaries.
- Change model context size or generation defaults.
- Add a new identity system when conversation/message IDs already exist.
- Run tests, builds, model loads, inference, benchmarks, GPU queries, or hardware checks.
- Treat generic llama.cpp documentation as proof of the custom Worker behavior.

Read-only source inspection and documentation updates are in scope. If access to the actual Worker source or build identity is missing, record the exact missing artifact and stop short of guessing.

## 7. Completion criteria

P8.2 is complete when:

- The actual Worker implementation and llama.cpp revision are identified, or the precise source/provenance gap is documented.
- One full Tool-call/result/resume cycle is traced in source, including repeated cycles.
- The model's context and KV-cache continuity behavior is explained with evidence.
- Per-stage prompt construction, template/tokenizer accounting, generation reservation, and overflow handling are established.
- Multimodal behavior and its accounting guarantees are documented.
- Conversation isolation and message-ID/history-change semantics are understood.
- The narrowest viable Worker-owned Context Management integration boundary is identified.
- Findings are added to the investigation record.
- No implementation strategy is selected until the investigation findings have been reviewed.

## 8. Next step after this slice

Review the findings together, then decide the Context Management contract and implementation sequence. In particular, only then decide how Tool results should be represented or reduced, how much context should be reserved for continuation, and whether persistent summaries need a watermark, diff/change tracking, or both.


## 9. Investigation progress checkpoint (2026-12-21)

The user clarified that the custom llama.cpp build is built from their fork branch in their Git repository. We can inspect and, if the investigation later requires it, modify files on the relevant fork branch; the user will build and test those changes. Therefore, do not treat the absence of a local shell/version command as a blocker to source investigation. The exact commit corresponding to the currently built binary is still useful provenance, but source inspection should proceed against the fork branch rather than upstream llama.cpp.

**Source inspected:** [`napolonia/llama.cpp`, branch `bettervramd-vmm`](https://github.com/napolonia/llama.cpp/tree/bettervramd-vmm), inspected HEAD `4ca27e05cfe2c465b538eda14729f64eeded150c`. This is the fork source revision inspected, not yet proof that the currently installed binary was built from that exact commit.

### 9.1 Native Tool cycle: confirmed in fork source

Relevant implementation: `tools/server/server-ipc.cpp`, especially `server_ipc_context::dispatch_model_turn()` and its request/Tool-result handling; chat-completion processing is in `tools/server/server-context.cpp` and the chat/template helpers in `tools/server/server-common.cpp`.

The dispatcher maintains a message array for the logical model turn and loops through inference stages:

1. Copy the current message array into a chat-completion generation payload.
2. Submit that payload through the internal `/v1/chat/completions` route.
3. Consume the response stream and collect the completed Tool-call batch.
4. Append an assistant message containing the round's text content and Tool calls.
5. Wait for the correlated Tool results.
6. Append Tool result messages to the same message array.
7. Submit the updated array as another chat-completion request.

This is one logical Worker turn, but each Tool resume is a **new chat-completion request**, not a continuation of the same active generation call. Repeated Tool cycles follow the same loop. This accounts for the observed experience of thinking, calling a Tool, waiting, receiving its result, thinking again, and then answering.

### 9.2 Reasoning-channel continuity: confirmed in fork source

The SSE accumulator emits separate reasoning deltas from `reasoning_content` / `reasoning` / `thinking` fields. In the native dispatcher, the accumulated assistant message for the next stage is built from the round's ordinary text channel and Tool calls. The separate reasoning-channel text is not added as `reasoning_content` to that next-stage message array.

Consequently, streamed reasoning may be visible to the UI and included in usage accounting without being replayed into the next prompt. Logical turn continuity does not mean the model's previous private reasoning text or latent generation state is preserved. The next stage reasons from the re-submitted conversation, including the assistant Tool call and Tool result.

### 9.3 Template and tokenization: confirmed in fork source

Every stage re-enters the internal chat-completion route. The route applies the active model's chat template, including Tool definitions and applicable template options, and tokenizes the rendered prompt before queuing inference. Multimodal requests use the MTMD prompt-processing path.

Thus each Tool resume re-renders and re-tokenizes the full current message array. The native dispatcher does not pass through betterVRAMd's Python `generate_messages()` preflight.

### 9.4 Output budget and context capacity: confirmed in inspected source, runtime values still model-dependent

The native dispatcher carries remaining output-token and reasoning budgets across Tool rounds and decrements them using per-round usage. Usage is aggregated across the logical turn.

The llama.cpp server derives the slot context from the loaded llama context, with applicable per-slot and model-context caps. It rejects a prompt whose token representation exceeds the slot context. However, the inspected native Tool loop does not preflight the next prompt using `prompt_tokens + remaining_max_tokens <= slot_context`. With context shifting disabled, generation can exhaust the available context; an oversized resumed prompt is rejected rather than compacted by this Tool loop.

Important distinction: carrying a turn-wide output budget does not reserve context headroom for the next assistant response after a Tool result. Exact effective capacity depends on the loaded model and runtime configuration.

### 9.5 KV-cache behavior: confirmed in inspected fork source

Each resume is a new request, but llama.cpp prompt caching can reuse a matching common prefix from the previous slot prompt and restore corresponding sequence/KV state. This is opportunistic reuse between requests, not an uninterrupted generation session or durable per-conversation context storage. Reuse depends on the rendered/tokenized prompt prefix matching the cached state. The separate non-contiguous cache-reuse mechanism is disabled by its default setting in the inspected configuration.

The Worker still reconstructs the full message array and the server applies the template and tokenizer on every stage. Cache reuse is an optimization underneath that request lifecycle, not a substitute for context preparation.

### 9.6 Multimodal accounting: confirmed mechanism; exact model-specific implications remain open

The MTMD path represents media chunks in the server token sequence using placeholder entries, with the number of entries based on the media chunk's token count. The same processing path separately tracks llama context positions, and the source notes that media token count and position count need not be one-to-one (for example, M-RoPE).

The current task prompt-size guard uses the server token sequence length. When MTMD is active, the inspected code disables context shifting and non-contiguous cache reuse. Exact implications for the actual model's position accounting, media cache reuse, and effective context capacity still need to be established against the runtime/model path.

### 9.7 Conversation identity at the native boundary: confirmed gap

The betterVRAMd Manager's native Worker payload includes `turn_id`, messages, Tools, and generation options. It does not currently include `conversation_id` or canonical message IDs. The C++ dispatcher correlates pending Tool work using the turn identity and keeps the active turn's message array in its own turn state.

Existing conversation/message IDs remain the chosen basis for derived-context coverage. However, Worker-owned Context Management cannot currently associate a request with a durable per-conversation derived-context record using the present payload alone. The IPC/context contract will need to carry the existing conversation identity and whatever source-coverage metadata the later design requires. Do not invent a parallel ID system.

### 9.8 Source/build provenance

The fork branch source currently inspected contains the native model-turn dispatcher and Tool-result loop. Project development notes record earlier local checkout/build milestones (`cab85e9` on 2026-12-06 and a source fast-forward to `ec3cab9` on 2026-12-08), both before the native dispatcher work added on 2026-12-17. The user has clarified that the custom build comes from their fork branch and that they will build/test if source changes are needed.

The remaining provenance detail is the exact fork commit used for the currently built binary. This is not a reason to stop read-only investigation of the fork source. Any future source changes should be made on the fork branch, with the user responsible for building and runtime validation.

### 9.9 Remaining P8.2 investigation items

- Complete the exact source trace of slot scheduling and concurrent/interleaved turns to establish how one Worker isolates conversations and KV state.
- Establish exact media position accounting and prompt-cache behavior for the actual multimodal model path.
- Inspect edit, deletion, and branch semantics in the canonical conversation store to determine whether message-ID watermarks alone can represent derived-context coverage and invalidation.
- Identify the narrowest Worker-owned context-preparation boundary that runs before the initial inference and after every Tool result.
- Record the precise fork commit used for the local binary when available, especially before relying on behavior that may differ between source and executable.

P8.2 remains open. These findings do **not** select a Tool-result summarization strategy, a result-size policy, a context reservation strategy, or a persistent-summary schema. Those decisions remain deferred until the remaining investigation is complete and reviewed.
