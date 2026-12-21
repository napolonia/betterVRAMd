# P8.2 — Native Worker and llama.cpp Context Lifecycle Investigation (SLICE TEMP)

**Status:** In progress. Read-only source review underway; exact local executable revision remains unverified. No implementation decisions or production changes are authorized by this slice.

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

Preliminary source-backed findings are recorded in [Context Budgeting and History Compaction (TEMP)](CONTEXT_BUDGETING_TEMP.md), under **P8.2 source investigation — preliminary findings**.

Confirmed against the public `napolonia/llama.cpp` `bettervramd-vmm` source at `4ca27e05cfe2c465b538eda14729f64eeded150c`:

- Native Tool continuation re-submits the full updated message array as a new chat-completion request for every inference stage.
- Separate reasoning-channel deltas are not included in the assistant message replayed after a Tool result.
- Each stage reapplies the model chat template and tokenizes the rendered prompt.
- Output and reasoning budgets are carried across the logical turn, but remaining output capacity is not pre-reserved against each new prompt's context size.
- Prompt caching can reuse an identical common prefix between requests; it is not an uninterrupted generation session.
- MTMD media token entries and llama context positions have distinct accounting.
- The current native IPC payload carries a turn ID but no conversation ID or canonical message IDs.

**Blocking next action:** establish the exact local `~/llama.cpp` source HEAD and `build-cuda/bin/llama-server` build identity. The latest explicit llama.cpp build milestone recorded in project documentation is `cab85e9` (2026-12-06). The local source checkout was later recorded as fast-forwarded to `ec3cab9` (2026-12-08), but no later native Worker build is documented. Both revisions predate the native model-turn dispatcher added on 2026-12-17, so neither can be assumed to describe the current executable.

P8.2 remains open. The remaining investigation items in Section 8 are still required; no implementation strategy has been selected.
