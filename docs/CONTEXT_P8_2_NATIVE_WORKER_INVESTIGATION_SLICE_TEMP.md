# P8.2 — Native Worker and llama.cpp Context Lifecycle Investigation (SLICE TEMP)

**Status:** Source investigation complete; architecture/contract review in progress. The exact commit used for the currently built local executable is not yet recorded. No production changes are authorized by this slice.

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


### 9.10 llama.cpp slot scheduling and cache isolation: confirmed in fork source

Relevant source:
- `tools/server/server-context.cpp`: `server_slot`, slot initialization, task dispatch and slot release.
- `tools/server/server-slot-sched.cpp` / `.h`: `server_slot_sched::select()`, free-slot selection, prompt cache lookup and restore.

The server initializes a fixed pool of `n_parallel` slots. Each slot receives a numeric slot ID, and the same ID is used as the llama sequence ID when its prompt tokens/embeddings are submitted. Each slot maintains its own prompt-token history and associated KV sequence state. When a slot is cleared, its own sequence memory is removed.

A slot is not permanently associated with a logical model turn or conversation. For each new chat-completion task, the scheduler:
- Honors an explicitly requested slot ID if one is supplied.
- Otherwise may select an idle slot with sufficient longest-common-prefix similarity when `slot_prompt_similarity` is enabled.
- Otherwise selects an empty slot first, then the least-recently-used idle slot.

The native model-turn dispatcher submits each inference stage through the ordinary chat-completion route and does not provide a conversation-pinned slot ID. Therefore, a Tool resume is not guaranteed to use the slot used by the preceding stage. Slot-local KV state is isolated by sequence ID while a task occupies that slot, but slot identity is an execution/cache detail, not durable chat identity.

The optional prompt cache is also content-based rather than conversation-based. It searches cached prompt token sequences for a longest common prefix with the new rendered/tokenized prompt, with LoRA compatibility checks. A cached sequence/KV state can be restored into the selected slot. Cache entries can be evicted, and the cache does not store a conversation ID or canonical message IDs. This is opportunistic acceleration only.

**Implication:** a conversation's context must be represented in the request messages (or another explicit durable context representation) every time. Neither slot affinity nor prompt-cache retention can serve as the source of truth for per-chat Context Management. Concurrent turns may use different slots; sequential turns from the same chat may also use different slots.

### 9.11 Canonical conversation edits, backups, branches and deletion: confirmed in betterVRAMd source

Relevant source:
- `vramd/db/database.py`: `edit_message_in_conversation()`, `create_conversation_branch()`, `_eligible_branch_prefix()`, `get_context_messages_for_turn()`, `delete_conversation_with_attachments()`.
- `vramd/api/server.py`: `_prepare_queued_conversation_context()` and conversation edit/branch API handlers.

**In-place edit of the latest user turn:**
- The existing database message row and its `messages.id` are retained.
- Its content is replaced, its `client_message_id` is changed to a newly generated edit identity, and its request/retry/generation metadata is reset.
- Following assistant messages are removed, together with Tool events associated with the replaced request(s).
- Therefore, a source watermark based only on the message's database ID cannot detect that the content represented by that same ID has changed. The client message identity changes, but a derived-context record must not assume the database message ID is immutable content identity.

**Edit while preserving the previous continuation:**
- The active target and following messages are moved to backup state, and a new user-message row with a new database ID and new client message ID is inserted at the edited position.
- Associated Tool events are moved to backup state as well.
- The ordinary conversation context path excludes backup messages/events. Restoring a backup replaces the active continuation with the preserved one.
- Backup state is a recoverable alternate continuation, not part of the default active inference history.

**Edit/assistant branch:**
- Branch creation inserts a new conversation with a new conversation ID, records `parent_conversation_id` and `forked_from_message_id`, and copies an eligible prefix.
- Every copied message receives a new database message ID. The edited target receives a new client message ID for the new branch.
- Attachment references are cloned and remapped to branch-owned attachment IDs.
- The branch prefix filters incomplete/unanswered turns and normalizes some failed/interrupted assistant outcomes to their available partial text.
- The source conversation remains separate from the new branch.

**Conversation deletion:**
- Deleting a conversation deletes the conversation row in a transaction; the schema uses cascading foreign keys for its messages, attachments and Tool events. This is whole-conversation deletion, not evidence of an independent single-message deletion operation.

**Implication:** conversation ID plus a simple highest-message-ID watermark is not enough for reliable derived-context coverage. IDs are not an ordering mechanism, in-place edits can change content without changing the database message ID, branch copies have new IDs, and backups are excluded from the active history. The later context-storage design needs a way to identify the exact active source revision/coverage represented by a derived summary and detect when that source changes. The precise representation (version, content fingerprint, ordered coverage set/ranges, or change records) remains undecided.

### 9.12 Existing context-selection semantics and the native Worker integration boundary

The current API reconstructs persistent chat context immediately before Manager submits the queued request. It uses `conversation_id`, the current `client_message_id`, and selected `client_message_ids` to reload selected completed turns from the database. Earlier pending turns without a persisted assistant outcome are omitted. Persisted assistant Tool-protocol messages are expanded into structured inference messages; transient continuation Tool protocol is appended separately. This selection/reconstruction is API/database-owned today.

The Python Worker wrapper's `run_model_turn()` forwards the payload to the backend's `request_model_turn()`. The Python IPC client sends one `model_turn` request and separately sends Tool outcomes using `tool_result`. It does not rebuild the prompt after a Tool result.

In the fork's C++ `server_ipc_context::dispatch_model_turn()`, the full logical-turn message array is initialized from the IPC payload. Inside its loop, immediately before every call to `routes.post_chat_completions()`, it assigns the current array to `generation["messages"]`. After a Tool result batch arrives, the C++ dispatcher appends the assistant Tool-call message and Tool result messages to that array, then loops back through the same point.

This makes the C++ dispatch loop immediately before the internal chat-completion route the **only existing single boundary in the native path that is naturally reached for both the initial stage and every Tool-resumed stage**. The API preflight before `run_model_turn()` only sees the initial prompt; the Python Worker wrapper does not see the updated message array after each Tool result.

The current IPC `model_turn` payload validates and carries `turn_id`, `messages`, optional `tools`, and optional `generation`; it does not carry `conversation_id` or canonical message IDs. The C++ pending-turn registry correlates Tool results by logical `turn_id` and Tool-call IDs, not by conversation identity.

**Integration consequence, not an implementation decision:** if Context Management remains implemented in betterVRAMd's Python layer, the native C++ loop currently has no callback that asks that layer to prepare or budget each updated message array. A future design must explicitly address this cross-boundary requirement, for example by changing where the per-stage loop is owned or by defining an IPC preparation exchange. No approach is selected here. The C++ pre-route location is the proven lifecycle boundary; the eventual subsystem ownership and communication contract still need design review.

### 9.13 Remaining P8.2 investigation items

- Establish exact media position accounting and prompt-cache behavior for the actual multimodal model path, including any model-specific runtime differences not resolved by source inspection.
- Identify the final Context Management contract across the Python Worker wrapper and C++ native Tool loop, without prematurely selecting an IPC redesign.
- Record the precise fork commit used for the currently installed local binary when available, especially before relying on behavior that may differ between source and executable.
- Complete a final review of the findings and then identify the implementation boundary/contract with the user.

P8.2 remains open. The source now confirms that llama.cpp slots and prompt cache are not conversation storage, and that canonical history supports in-place edits, backup continuations, branches and conversation deletion with materially different identity semantics. These findings do **not** select a Tool-result summarization strategy, result-size policy, context reservation strategy, or persistent-summary schema.


### 9.14 Multimodal token/position mapping and prompt-cache matching: confirmed in fork source

Relevant source:
- `tools/server/server-common.cpp`: `process_mtmd_prompt()`, `server_tokens::pos_next()`, `server_tokens::size_up_to_pos()`, `server_tokens::get_common_prefix()`, and media-aware prefix hashing.
- `tools/server/server-common.h`: `server_tokens` representation and documented token/position distinction.
- `tools/server/server-context.cpp`: per-slot prompt-size guard and MTMD chunk processing/decoding.

The chat path extracts media payloads and passes the rendered prompt plus media buffers to `process_mtmd_prompt()`. That calls `mtmd_tokenize()` and builds a media-aware `server_tokens` sequence. Media is not reduced to an ordinary text token: the sequence contains `LLAMA_TOKEN_NULL` placeholders and a mapping to the corresponding media chunks.

The source explicitly documents that a media chunk can occupy multiple token-list entries and that token count and model positions are not necessarily one-to-one. Its example has each image represented by three token-list entries but two positions. `server_tokens::pos_next()` and `size_up_to_pos()` account for the chunk's separate `n_tokens` and `n_pos` values. M-RoPE additionally assigns multi-axis positions when the media embeddings are decoded.

The generic prompt-size guard compares `task->n_tokens()` against the slot context limit. For MTMD, that task token count is based on the media-aware token-list representation. The source separately maps media chunks to model positions during decode. Therefore, a plain text tokenizer count is insufficient, and even the server's task token-list length should not automatically be treated as an exact scalar count of model positions for every multimodal model. Exact effective capacity needs to respect the model's MTMD chunk and position mapping.

For cache matching, `server_tokens::get_common_prefix()` compares text token IDs and, for media chunks, compares the MTMD chunk ID and token count. Prefix hashes also incorporate media chunk ID, starting index and token count. The prompt cache can therefore identify matching multimodal prefixes at the server-token representation level. The separate non-contiguous cache-reuse mechanism remains disabled for MTMD, and context shifting is disabled for multimodal operation in the inspected server path.

This confirms two distinct things:
- Prompt-cache prefix matching has explicit media-chunk identity handling; it is not merely comparing text token IDs.
- The server's media token-list representation and actual model position mapping are separate accounting dimensions. The cache's ability to recognize a media prefix does not itself establish a universal media context-cost formula.

**Remaining limitation:** source inspection establishes the generic MTMD representation and mapping rules, but not the exact effective context cost for every model/media type or the currently installed binary's model-specific runtime. No runtime/model load or inference was performed.


### 9.15 Exact betterVRAMd native payload construction point: confirmed

Relevant source: `vramd/core/manager.py`, inside `VRAMDManager._execute_inference()` native-model-turn branch.

Manager builds the native payload as:
- `turn_id`
- a deep copy of `request.structured_messages`
- a deep copy of `request.tools`
- generation options

It then calls the selected Worker object's `run_model_turn()`. The current payload construction does not add `conversation_id`, canonical message IDs, or the API's selected `client_message_ids`. Those selection details currently live in the API's request-scoped `_queued_conversation_contexts` bookkeeping and are consumed by API-side context reconstruction before Manager dispatch.

This identifies the current transport boundary precisely:
- API reconstructs selected canonical messages before Manager dispatch.
- Manager constructs the native logical-turn payload.
- Python Worker forwards that payload through `request_model_turn()`.
- C++ `dispatch_model_turn()` owns the internal loop and mutates the active message array after Tool results.

Thus adding conversation identity to the initial payload is a Manager/request-contract concern, but making updated context after every Tool result visible to Python Context Management still requires an explicit per-stage exchange with the C++ loop or moving ownership of the stage loop. These are separate integration problems and must not be conflated.


### 9.16 Existing IPC threading makes a per-stage preparation exchange feasible: confirmed in fork source

Relevant source: `tools/server/server-ipc.cpp` and `tools/server/server-ipc.h`.

The private IPC context starts two independent threads:
- `run()` reads the main framed IPC stream. For each ordinary request, it launches a detached dispatcher thread, allowing the reader to continue accepting further requests while a command is executing.
- `run_control()` reads the separate cancellation descriptor. This channel currently carries cancellation request IDs, not ordinary request/reply messages.

The native model-turn dispatcher runs on its own detached request thread. The main IPC reader remains available while that thread waits for Tool results. Incoming `tool_result` commands are dispatched independently, correlate against the pending logical turn and Tool-call ID, store the result under the turn mutex, and notify the waiting dispatcher.

**Implication:** a future context-preparation exchange can plausibly use the existing main framed IPC stream, not the cancellation descriptor. The model-turn dispatcher could emit a uniquely correlated preparation event and wait on per-turn/per-stage state; Python's existing IPC reader could receive that event, invoke Worker-owned Context Management, then send a new context-preparation reply command. The main C++ reader can dispatch that reply while the model-turn thread waits, following the same broad concurrency pattern already used for Tool results.

This is a feasibility finding, not a finished protocol design. The current IPC contract has no context-preparation event/reply, no stage correlation field, and no wait/timeout/cancellation/error semantics for such an exchange. Those would need to be designed explicitly. The existing write mutex serializes outbound frames, so events and ordinary responses can share the channel without concurrent frame interleaving. The current IPC implementation is POSIX-only.

### 9.17 Separate message-mutation and exact-accounting boundaries: confirmed route ordering

Relevant source: `tools/server/server-ipc.cpp`, `tools/server/server-context.cpp`, and the chat/template and MTMD processing helpers in `tools/server/server-common.cpp`.

The native dispatch loop's pre-route point, immediately before `routes.post_chat_completions()`, has the complete current structured message array and is reached for the initial stage and every Tool resume. It is therefore a natural place for a context-preparation exchange that returns a revised message array.

However, this point is upstream of chat-template application and prompt processing. The route subsequently applies the active template and constructs the text or MTMD prompt representation. Consequently:
- A pre-route Context Management callback can inspect and mutate structured messages, preserve Tool protocol, and attach stage metadata.
- It cannot claim an exact final prompt-token or multimodal-position count merely from the structured messages it receives.
- Exact validation needs access to the post-template, post-tokenization/prompt-processing representation, or a native server-side accounting/validation operation that uses the same processing path as the actual request.
- The existing ordinary `/tokenize` route is not by itself proof of exact MTMD position cost; the earlier MTMD findings distinguish server token-list entries from model positions.

This suggests two *logical responsibilities* may exist even if implementation keeps them in one native component: (1) prepare/return the structured message representation before route submission, and (2) validate the rendered prompt against effective context capacity using the actual server processing path. Whether these are separate hooks, a native prepare-and-validate operation, or another design remains open.

### 9.18 Architecture options now technically grounded, but not selected

The user's clarification establishes that both betterVRAMd and the llama.cpp fork are under project control. Existing connection patterns are preferred where useful, but they are not immutable constraints. Database schema, identity metadata and IPC payloads may be extended as the design requires; existing conversation/message IDs remain the starting point rather than a prohibition on additional revision/coverage metadata.

The source investigation now supports these options for later comparison:

**A. Native-only Context Management in the llama.cpp fork**
- Naturally sees every stage and has direct access to the server's model/template/tokenizer/MTMD processing.
- Could prepare and validate messages without a Python round trip.
- Durable per-conversation state would still need a clearly owned persistence interface. Duplicating betterVRAMd's canonical history or database ownership inside llama.cpp would be undesirable.

**B. Native interception with a per-stage IPC exchange to betterVRAMd**
- Preserves Worker ownership/orchestration of Context Management and betterVRAMd ownership of durable conversation-derived state.
- Can reach the initial stage and every Tool resume without moving the native Tool loop.
- The existing IPC threading pattern makes request/reply feasible in principle.
- Requires explicit correlation, cancellation, failure, and stage semantics, plus a native accounting/validation path after template and multimodal processing.

**C. Move the stage loop to Python**
- Would make Python Context Management see every stage directly.
- Would also move or duplicate currently native responsibilities for streaming, Tool-call collection, Tool-result waits, output/reasoning budget accounting, and turn completion.
- This is a broader ownership change and should not be assumed simpler merely because Context Management is Python-owned.

No option is selected. The next design review should compare implementation complexity, ownership clarity, exact accounting, failure behavior, and preservation of the existing native Tool-turn semantics. In particular, do not implement a callback or schema based only on the feasibility finding.



### 9.19 Existing Tool event handoff is a direct pattern for Context Management: confirmed

Relevant betterVRAMd source:
- `vramd/worker/ipc.py`: `WorkerIPCClient._reader_loop()`, `_dispatch_response()`, `request_model_turn()`, and `send_tool_result()`.
- `vramd/inference/llama_cpp.py`: `LlamaCppBackend.run_model_turn()` and `submit_tool_result()`.
- `vramd/core/manager.py`: native `relay_turn_event()` callback in `_execute_inference()`.
- `vramd/api/server.py`: `_run_queue_worker()`, `emit_turn_event()`, `_handle_native_worker_tool_call()`, and queued stream-consumer event handling.
- `vramd/worker/turn_registry.py`: `LiveWorkerTurnRegistry`.

The current Tool event flow is deliberately split across threads:

1. The Python IPC reader receives a C++ `turn_event` and invokes the registered callback synchronously.
2. Manager's `relay_turn_event()` forwards the event to the API callback. Its source comment explicitly requires the IPC reader callback to remain transport-only.
3. API `emit_turn_event()` publishes the event to the request's stream queue; it does not execute Toolbox work.
4. A separate queued stream-consumer thread receives the `worker_turn_event` and calls `_handle_native_worker_tool_call()`.
5. That handler dispatches Toolbox and serializes the outcome.
6. `LiveWorkerTurnRegistry` correlates the result to the active turn and invokes the registered `submit_tool_result` callback.
7. The backend sends a separate `tool_result` IPC request. C++ accepts it on the independent IPC reader/dispatcher path, stores it against the pending turn and Tool-call ID, then notifies the waiting model-turn thread.

This is not merely an architectural analogy: it is the existing mechanism that allows the native turn thread to wait while Python handles work and returns a correlated response.

**Critical threading constraint:** `WorkerIPCClient._dispatch_response()` invokes `on_turn_event` synchronously on its dedicated reader thread. That reader is also responsible for receiving the acknowledgement for any new IPC request. Therefore, a context-preparation event handler must not synchronously call a request method that waits for its reply/acknowledgement from inside the reader callback. Doing so can block the only reader that can complete that request. The event must be handed off to another thread/consumer, as the existing Tool path does.

A future context-preparation exchange can follow the same broad pattern:
- C++ emits a correlated per-stage preparation event on the active `model_turn` request.
- Python IPC reader validates and forwards it only.
- Manager/API queues it to a non-reader consumer.
- Worker-owned Context Management prepares the stage and returns a response through a registered live-turn callback.
- Python sends a dedicated context-preparation reply command.
- C++ accepts and correlates that reply, wakes the waiting model-turn thread, and uses the returned structured messages before submitting the stage to the chat-completion route.

This is a candidate flow, not a finalized protocol. The existing live-turn registry currently stores a Tool-result callback only; a context callback or a more general correlated turn-response interface would be a later contract choice. Similarly, the current IPC client only accepts `status`, `text_delta`, `reasoning_delta`, and `tool_call` turn-event types. A context-preparation event type and payload validation would need to be added deliberately.

### 9.20 Existing API consumer and live-turn registry provide the right execution lane

The API's `_run_queue_worker()` runs Manager dispatch and publishes request events. Its `emit_turn_event()` callback only places typed events onto the stream queue. The API's stream-consumer path processes those events separately; Tool-call events are dispatched there, and the active turn is registered with a callback that can submit Tool outcomes independently.

The registry invokes the stored callback outside its lock for approval outcomes, because that callback performs an IPC operation. Immediate Tool outcomes are also delivered through the registered callback after the Toolbox result has been prepared. This demonstrates that the existing architecture already separates:
- native turn waiting,
- IPC event reading,
- API event consumption,
- external Tool execution,
- and correlated response delivery.

**Design implication:** Context Management should not run inside the IPC reader callback, inside the C++ socket reader, or inside the Toolbox. The existing API/Worker event-consumer lane is a viable place to invoke Worker-owned Context Management and then return its result to the native stage waiter. The exact class/module ownership can be decided when the subsystem contract is designed.

### 9.21 Context-preparation exchange requirements exposed by the existing pattern

The source review identifies protocol requirements that a future design must cover:

- **Correlation:** active IPC request ID, logical `turn_id`, and a distinct stage identity. A per-turn sequence can help order events, but should not be overloaded as the only identity if replies may be delayed or retried.
- **Single outstanding stage:** the native loop is sequential today. The protocol should explicitly state whether only one preparation request can be pending per logical turn.
- **Reply semantics:** prepared structured messages plus any context metadata needed for later accounting/diagnostics; no canonical-history mutation.
- **Failure semantics:** preparation failure, invalid reply, duplicate reply, unknown turn/stage, and worker shutdown must wake the native waiter with a defined failure rather than leave the turn blocked.
- **Cancellation:** current turn cancellation is tracked by the originating IPC request ID and wakes Tool-result waits. A preparation wait must observe the same cancellation/shutdown state.
- **Ordering:** the prepared assistant Tool-call and matching Tool result messages must remain a coherent protocol exchange. Context Management must not leave a Tool result without its call, remove an unresolved call, reorder calls/results, or silently change Tool-call identity.
- **Reader-thread safety:** event callbacks only validate/forward/enqueue. Any blocking Context Management work and reply IPC call happen on a separate consumer/executor.
- **Frame and payload sizing:** the current IPC frame maximum is 32 MiB. This is a transport ceiling, not a context budget or permission to truncate structured content.
- **Turn lifecycle:** the live-turn registry must retain the response callback until the native turn finishes and remove pending stage/approval mappings on terminal completion or cancellation.

These are requirements for a later protocol design, not an instruction to add all of them as production code now.



### 9.22 Native Tool batches establish a natural safe point for context preparation: confirmed

Relevant fork source: `tools/server/server-ipc.cpp`, especially `dispatch_model_turn()`, `register_tool_calls()`, and `wait_for_tool_results()`.

A generated Tool-call batch is validated as a complete set before any Tool-call events are emitted. The dispatcher registers every Tool-call ID in the batch against the active logical turn, then emits the individual Tool-call events. The API can execute those calls independently and return their outcomes through separate `tool_result` IPC requests.

The native dispatcher then waits for **all Tool results in that batch**. It collects them in the original Tool-call order and only then appends the assistant message containing the complete Tool-call batch and the matching Tool result messages to its current message array. The next loop iteration submits the updated array.

This means the existing native stage boundary after a Tool batch is already naturally after the complete assistant-call/result exchange has been assembled. A context-preparation interception there would not need to operate on a partially returned batch under the current sequential loop.

The event `sequence` counter is monotonic for the entire logical turn, not reset for each inference stage. That gives the receiver an ordering signal across status, text, reasoning and Tool-call events. A separate stage identity is still advisable for a request/reply protocol: event sequence identifies event order, while a stage identity identifies the exact preparation operation to which a reply belongs.

The current Tool-result wait uses the active turn's condition variable and checks worker shutdown and cancellation of the originating IPC request. A context-preparation wait can reuse the same broad wait/notify lifecycle, but should have distinct pending-reply state and validation rather than overloading the Tool-call result map. This keeps Tool-call IDs and context-stage correlation semantically separate.

**Protocol preservation implication:** the natural current preparation point is after the complete Tool-result batch has been appended and before the next route submission. Context Management should receive the whole current structured message array at that point, not individual Tool results in isolation. If later designs support partial/streaming Tool outcomes or concurrent stage execution, this assumption must be revisited.



### 9.23 Actual prompt rendering, multimodal tokenization, and context guard: traced end to end

Relevant llama.cpp fork source:
- `tools/server/server-common.cpp`: `oaicompat_chat_params_parse()`, `process_mtmd_prompt()`, and `server_tokens`.
- `tools/server/server-context.cpp`: `server_routes::post_chat_completions`, `handle_completions_impl()`, slot initialization, task admission and generation context checks.
- `tools/server/server-task.h`: `server_task::n_tokens()`.
- `tools/server/server-common.h`: `server_tokens::size()`, `pos_next()`, and `size_up_to_pos()`.

The internal chat-completion route has a concrete processing sequence:

1. `post_chat_completions` parses the JSON body and calls `oaicompat_chat_params_parse()`.
2. That parser converts structured messages and Tools to the common chat representation, resolves template kwargs/reasoning settings, applies the active `common_chat_session` template, and puts the rendered prompt string into `data["prompt"]`.
3. `handle_completions_impl()` receives that rendered prompt. With multimodal support active for the OpenAI-compatible chat path, it calls `process_mtmd_prompt()`; otherwise it calls the normal prompt tokenizer.
4. The resulting `server_tokens` are moved into a `server_task`.
5. The task is queued. Once assigned to a slot, its prompt size is checked against that slot's effective context capacity.

This gives us two real native processing boundaries after the pre-route structured-message callback:
- **Post-template / pre-tokenization:** rendered prompt string is available, with template already applied. This is useful for template-aware text accounting but is not yet enough for multimodal accounting.
- **Post-tokenization / pre-task-queue:** the actual `server_tokens` representation exists, including MTMD chunk mapping. This is the earliest point with the same processed prompt representation that the server task will carry into scheduling.

#### Effective slot context capacity

The server calculates `n_ctx_slot()` as:
- `llama_n_ctx_seq(ctx_tgt)`,
- capped by `--kv-unified-per-slot` when configured,
- then capped by `llama_model_n_ctx_train(model_tgt)`.

Every slot receives this `n_ctx_slot()` value as `slot.n_ctx`. The server metadata also reports the slot context size. Thus the authoritative capacity is runtime-derived by the loaded llama context and server configuration, not simply the model's advertised training context or the raw CLI `-c` value.

#### Important nuance: server token-list size versus model positions

`server_task::n_tokens()` returns `server_tokens.size()`, i.e. the number of entries in the server's token/media representation. The admission guard compares this value with `slot.n_ctx`. The generation context-exhaustion guard also compares `slot.prompt.n_tokens()` with `slot.n_ctx`.

For multimodal input, `server_tokens` explicitly documents that a media chunk can occupy multiple token-list entries and that token-list entries do not necessarily map one-to-one to model positions (M-RoPE). It separately exposes `pos_next()` and `size_up_to_pos()` to account for model positions. Therefore:
- The **current server admission/generation guard semantics** are based on `server_tokens` entry count.
- The **underlying model position mapping** is separate and media-aware.
- A Context Management preflight that intends to predict whether the current server will accept/stop a prompt must reproduce the server's current guard semantics.
- A more principled model-position budget would need to use the media-aware position mapping and be compared carefully with actual server admission behavior. It must not be casually described as identical to current `n_tokens()`.

This distinction matters before designing an exact accounting API. The safest native implementation would expose the processed `server_tokens` metrics and effective slot capacity from the actual route/task path, rather than asking Python to estimate them from text or to independently reimplement MTMD.

#### Output reserve is not currently part of prompt admission

The task's generation limit (`n_predict`, including the requested maximum output) is parsed into task parameters, but the inspected prompt admission check rejects based on prompt size versus slot context. It does not reject merely because `prompt_size + requested_n_predict` exceeds `slot.n_ctx`.

During generation, when context shifting is disabled, the server stops when the growing prompt/KV representation reaches the context boundary. Thus the native server currently enforces prompt admission and generation exhaustion, but does not guarantee the full requested output reserve will fit before generation begins.

A future Context Management budget can deliberately reserve headroom for the requested output and any policy margin. That would be an additional proactive policy, not a description of existing llama.cpp admission behavior. It should use the actual task output limit and the runtime slot capacity, and it must account for the media-aware representation correctly.

#### Consequence for interception design

The source now identifies a plausible three-step native pipeline:
1. Before route submission, exchange structured messages with betterVRAMd Context Management so it can compact/prepare the stage.
2. Inside the route, apply the actual chat template and process text/media through llama.cpp's own path.
3. Expose a native post-processing validation result based on the actual `server_tokens` representation, `slot.n_ctx`, and requested output limit before queueing the task.

This could be implemented as a native validation callback/result or a native prepare-and-validate operation. It is not necessary for Python to duplicate template or MTMD processing. The exact point for a second Python round trip remains a design trade-off: it must avoid repeating expensive media decoding/tokenization unnecessarily and must define what happens if post-processing validation says the prepared messages still do not fit.

No implementation approach is selected yet.



### 9.24 Post-tokenization validation can pause before task submission without losing the prepared prompt

Relevant fork source:
- `tools/server/server-ipc.cpp`: `dispatch_model_turn()` constructs `server_http_req` and synchronously invokes `routes.post_chat_completions(http_request)` on the model-turn dispatch thread.
- `tools/server/server-context.cpp`: `server_routes::post_chat_completions` parses the request, applies the chat template, then calls `handle_completions_impl()`.
- `handle_completions_impl()` tokenizes/processes the prompt into `server_tokens`, creates `server_task` objects, and calls `rd.post_tasks()`.
- The main IPC reader is a separate thread and remains available while the model-turn dispatch thread is executing the route.

This establishes a concrete synchronization opportunity:

1. Native model-turn dispatch invokes the chat route synchronously on its own request thread.
2. The route applies the template and creates the final text/MTMD `server_tokens`.
3. Before `rd.post_tasks()`, the route has the exact processed prompt representation and has not yet submitted the task to slot scheduling.
4. A per-request preparation/validation callback at this point could emit a correlated IPC event and wait for Python's decision.
5. The Python IPC reader remains free to receive the reply command on the main IPC channel, dispatch it independently, and wake the waiting route thread.
6. If accepted, the route can enqueue the same already-tokenized task. No template re-render or MTMD reprocessing is needed on the normal-fit path.

This is stronger than the earlier pre-route callback feasibility finding: the callback can be placed at the actual post-tokenization, pre-queue boundary, where it can report the same `server_tokens` metrics used by the task admission checks.

#### What this does and does not solve

- **Normal accepted prompt:** the prepared task can continue unchanged, avoiding a second template/tokenization/MTMD pass.
- **Prompt needs compaction:** changed structured messages necessarily require a new rendered prompt and new token/media processing. The current route does not retain an automatic way to derive a new `server_tokens` object from only a changed message array. A retry/rebuild path or a route refactor would be needed.
- **Capacity:** the route can report effective slot capacity from the server's runtime context configuration. Current slots are initialized with the same `n_ctx_slot()` value. The current admission guard uses `server_task::n_tokens()`; a separate position metric can also be reported for visibility, but must not be conflated with current admission semantics.
- **Output reserve:** the callback can also receive the parsed task generation limit (`n_predict`) and apply a proactive headroom policy. This would add a Context Management policy on top of current server admission, not alter the description of the existing guard.

#### Threading and correlation

The `server_http_req` created by native model-turn dispatch already carries the originating `ipc_request_id` and `should_stop` cancellation predicate. A callback attached to this request can therefore use the existing request identity and cancellation lifecycle. The logical turn ID and a per-stage identity should accompany the event/reply as established in earlier findings.

The callback must wait on distinct context-preparation state, not reuse Tool-result state. The IPC reader must continue to do transport-only dispatch; Context Management runs on the separate API/Worker consumer lane and sends the reply through the main IPC channel. The waiting route thread then resumes and either queues the prepared task or follows a defined retry/error path.

#### Remaining design questions

1. Should the native callback return only an accept/reject decision, or should it also return a revised structured request when the current processed prompt fails policy?
2. If revised messages are returned, should the route loop back through chat parsing and prompt processing, or should a reusable preparation object expose a rebuild method while retaining attachment/file references?
3. Should Context Management see both current server admission count and media-aware model-position count, with an explicit field naming contract?
4. How should the policy handle a prompt that is within the server's hard admission limit but leaves insufficient requested output headroom?
5. What bounded retry/termination semantics prevent repeated compaction attempts without silently dropping Tool protocol or multimodal content?

The post-tokenization pause is now technically grounded. The compact/rebuild path and exact request/reply contract remain open; no implementation is selected.


### 9.25 Runtime capacity and requested output limit are both available at the route gate

Additional source confirmation:
- `server_context::get_meta()` populates `server_context_meta::slot_n_ctx` using `impl->n_ctx_slot()`.
- The same value is exposed in server model metadata as `meta.n_ctx` and in `/props` as `n_ctx`.
- Every slot is initialized with that same `n_ctx_slot()` result.
- `server_schema::eval_llama_cmpl_schema()` builds `task_params` from server defaults and request overrides before the task is queued.
- The generation output limit is `task.params.n_predict`; the schema accepts `n_predict`, `max_completion_tokens`, and `max_tokens` aliases.

Therefore the post-tokenization, pre-`rd.post_tasks()` gate can have both:
- The actual processed prompt representation and its current server token-list count.
- The effective runtime per-slot context capacity.
- The parsed requested generation limit, including defaults and request overrides.

A proactive Context Management policy can therefore evaluate prompt cost plus requested output reserve using the actual server values, without Python needing to independently resolve model context settings or guess which output-limit alias/default applied.

This does not mean every request's requested maximum output must be fully reserved by current llama.cpp behavior. It means the values needed for a separate Context Management headroom policy are already present at the gate. Any additional safety margin remains a policy decision.



### 9.26 Compaction rebuild and multimodal attachment ownership

Relevant fork source:
- `tools/server/server-context.cpp`: `post_chat_completions` and `handle_completions_impl()`.
- `tools/server/server-common.cpp`: `oaicompat_chat_params_parse()`, `oaicompat_content_load_media()`, `handle_media()`, and `process_mtmd_prompt()`.
- `tools/server/server-ipc.cpp`: native dispatcher retains the original `generation` JSON and replaces only its `messages` field between Tool stages.

The current OpenAI-compatible route parses a local copy of the JSON request body. During `oaicompat_chat_params_parse()`:
- It walks message content arrays.
- Image/audio/video entries are resolved by `handle_media()`. Depending on the source, this can read a local file, decode base64/data URI, or download a remote resource.
- The raw media bytes are appended to a separate `std::vector<raw_buffer>` owned by the route invocation.
- The parsed message content is mutated: media parts become internal `media_marker` text parts and the original media URL/data field is erased.
- The chat template is applied to those normalized messages.
- The rendered prompt and the separate media buffer vector are passed to `handle_completions_impl()`, which then calls `process_mtmd_prompt()` to create the actual media-aware `server_tokens`.

The media buffers therefore remain alive through prompt processing, but their ownership is local to the route call. They are not stored in the native logical-turn message array or in the `generation` JSON retained by `dispatch_model_turn()`.

#### What happens on a route retry today

The native dispatcher retains the original structured `messages` JSON and updates `generation["messages"]` after Tool results. It does not retain the route's parsed/normalized messages or the route-local media buffers.

If the route is called again with a revised message array, the normal chat route parses the JSON again. For media entries this can repeat file reads, base64 decoding, and remote downloads. It also repeats chat-template rendering and MTMD tokenization. This is correct from the current API contract, but potentially wasteful for a compaction retry.

#### Why normalized messages alone are not a sufficient cache

The internal media marker in normalized messages does not identify which raw media buffer belongs to which content part. The current parser preserves media ordering by pushing buffers into one flat vector while walking messages/content arrays. `process_mtmd_prompt()` receives the rendered prompt and that ordered buffer vector.

If Context Management removes or reorders older messages containing media, retaining the normalized prompt and the original flat media vector would risk associating media with the wrong marker unless an explicit mapping is also retained.

A future prepared representation would need one of:
- A stable per-media-part association between message/content identity and decoded media buffer.
- A per-message prepared-media bundle that can be retained or discarded together with that message.
- A simpler full rebuild from original structured messages, accepting that media resolution/decoding may repeat on compaction attempts.

No choice is selected. Existing conversation/message IDs can anchor source coverage, but media-part identity/mapping details may also be required for safe reuse.

#### Candidate retry strategies and trade-offs

1. **Re-enter the ordinary route with revised structured messages.** Simplest semantics and reuses the canonical parser/template/MTMD pipeline. It may re-resolve and re-decode retained media. It also needs a bounded retry counter so the route cannot compact forever.
2. **Retain a prepared request object with message-to-media associations.** Can reuse decoded buffers for retained media while rebuilding the prompt and MTMD token representation. Requires refactoring route-local ownership and introducing explicit media identity/association.
3. **Compact only text while preserving every media-bearing message unchanged.** Reduces some complexity but is a policy restriction, not a general solution. It still needs correct ordering and mapping if messages around media are removed.

For any strategy, a compacted request must be rendered and tokenized again because changing messages changes the template output and prompt. Reusing the old `server_tokens` after message mutation would be incorrect.

#### Tool protocol preservation during compaction

The native dispatcher stores the complete assistant Tool-call batch and ordered Tool results in its logical-turn message array only after all results have arrived. The route sees that full array on the next stage. A compaction retry must operate on the full structured message sequence and preserve the active assistant Tool-call/result exchange as a coherent unit. Media-bearing user messages may be candidates for coverage only if their media content is either retained with correct buffer association or deliberately represented by a separately validated derived artifact; silently dropping or detaching media is not acceptable.



### 9.27 Route-local request state remains alive across a pre-queue wait

The `post_chat_completions` route lambda creates the parsed request body, media `files` vector, and `common_chat_session`, then calls `handle_completions_impl()` synchronously and passes those objects by reference. `handle_completions_impl()` performs prompt processing and calls `rd.post_tasks()` before returning its response generator.

Therefore, a synchronous pre-`rd.post_tasks()` preparation wait inside `handle_completions_impl()` would keep the route invocation's parsed body, chat session, and decoded media buffers alive while Python evaluates the stage. An accepted task can be queued using the already-prepared `server_tokens` while those local objects remain valid.

If Python returns revised messages, the route can in principle update/reparse its request state before task creation. However, the current function signature receives parsed `data`, files, and session separately; it does not retain an explicit reusable original-request/preparation object. A clean implementation would need to make the retry/rebuild ownership explicit rather than mutating only the rendered prompt or reusing stale tokens.

This confirms that local object lifetime does not prevent the proposed gate. The remaining issue is deliberate ownership and reconstruction of request/media state, not a need to persist transient buffers in the database. Durable context state and per-request decoded media have different lifetimes and should not be conflated.


### 9.28 Canonical attachment identity and message association

Relevant betterVRAMd source:
- `vramd/db/attachments.py`: `AttachmentStore.save_image()`, `get_image()`, `stage_clones()`, and `get_image_input()`.
- `vramd/db/database.py`: message attachment-reference validation, `_attachment_ids()`, attachment CRUD, and branch attachment remapping.
- `vramd/api/server.py`: `_conversation_content_for_inference()` and `_prepare_queued_conversation_context()`.
- `vramd/api/image_context.py`: image selection and filtering.

#### Durable image representation

A saved image has two related but distinct records:
- The attachment row is keyed by a generated `attachment_id` and stores `conversation_id`, storage key, MIME type, byte size, SHA-256 and creation time.
- The canonical message stores an `image_attachment` content part containing `attachment_id`, MIME type, byte size and SHA-256.

The attachment table is conversation-scoped, not message-scoped. It does not record a canonical `message_id` or content-part index. The message JSON reference supplies the association. Message insertion validates that every referenced attachment belongs to the same conversation and that MIME type, size and digest match the stored metadata.

The image bytes live in the AttachmentStore filesystem. Retrieval verifies file type, size and SHA-256 before producing an `ImageInput`. The ID is therefore a lookup identity; the digest is the content-integrity identity.

#### Message selection and inference materialization

Immediately before queued inference, the API:
1. Reloads the conversation's active messages from the database.
2. Resolves which historical image attachments are relevant to the current user turn.
3. Adds the owning user messages to the selected message set when a selected image belongs to an otherwise unselected turn.
4. Filters unselected image references from each user message.
5. Resolves selected image references to verified image inputs and converts them into the inference message representation.

Historical images remain stored even when not selected for a particular request. The selection policy can reactivate an earlier image based on the current prompt or explicit image-context selection. Consequently, summary coverage cannot assume that an image is permanently irrelevant merely because it was omitted from one earlier inference request.

#### Edits, backups, branches and deletion implications

- In-place latest-user edits retain the database message row ID while changing its content and client message identity. An attachment set or content fingerprint can therefore change without the message row ID changing.
- Preserved edit continuations move prior active messages into backup state. Normal context selection excludes those backup messages. Restoring a backup changes which message content is active again.
- Branch creation clones every referenced attachment into a new conversation. It generates new attachment IDs and rewrites the copied message content references, while preserving the underlying MIME type, size and SHA-256. Branch messages also receive new database message IDs. Thus source and branch can refer to identical image bytes while having distinct conversation, message and attachment identities.
- Conversation deletion removes its attachment metadata and files. A deleted conversation's derived context must not outlive the conversation as an independently usable record.
- Attachment deletion removes the attachment record and file; canonical message JSON references are not rewritten by the attachment deletion method. A later context reconstruction will fail to resolve a dangling reference rather than silently receive the old bytes.

#### Library documents are a different persistence model

A `library_document` message part refers to a Library file using its Library ID and source metadata. During inference preparation, the API verifies the Library file and embeds a text snapshot into the in-memory message part. PDF snapshots also carry extracted-text digest, byte size and extraction-method metadata.

For edit and branch operations, the API prepares the content with snapshotting enabled and passes the mutated content back into the database operation. The resulting edited/branched canonical message can therefore retain the extracted text snapshot. The ordinary new-message append path validates/materializes the Library document for inference but appends the original submitted content, so the first stored version may remain a Library reference without the embedded snapshot. On later reconstruction, the API resolves the Library reference again if no snapshot is present. This distinction should be accounted for before treating a Library document's source ID as a durable content snapshot.

#### Derived-context coverage implications

A single highest message-ID watermark is not enough:
- Message IDs can remain stable while content changes.
- Active/backup status changes which messages participate in context.
- Branches create new IDs and remap attachment IDs.
- The same image digest can exist under different attachment IDs in separate branches.
- Library references can resolve to mutable/external Library availability unless an extracted text snapshot is stored with the message.
- Image selection is request-dependent and can re-include older image-bearing messages.

A robust derived-context record will need to describe the exact active source revision/coverage it represents, not merely the last message ID. Candidate evidence includes ordered message identity plus content/revision fingerprints, active/backup state, and attachment/document content identities (including image SHA-256 and, where applicable, Library source and extracted-text digests). Whether this becomes a revision counter, coverage manifest, fingerprint, or combination remains a design decision.

No production schema or implementation is proposed here. This subsection records current canonical behavior and the invalidation cases a later context-storage design must handle.

### 9.29 Active conversation selection, incomplete outcomes, Tool protocol persistence, and backup restoration

Relevant betterVRAMd source:
- `vramd/db/database.py`: `get_conversation()`, `_eligible_branch_prefix()`, `get_context_messages_for_turn()`, `edit_message_in_conversation()`, `restore_conversation_backup()`, `_serialize_tool_protocol()`, `_message()`, `create_tool_event()`, `update_tool_event()`, and `mark_incomplete_tool_events_interrupted()`.
- `vramd/api/server.py`: `_prepare_queued_conversation_context()`, `_record_native_tool_protocol_call()`, and `_complete_pending_native_tool_protocol_call()`.

#### Active versus backup history

`get_conversation()` returns active messages only (`is_backup = 0`) and separately exposes backup Tool events. Normal message retrieval therefore does not merge the preserved continuation into the active transcript.

When an edit preserves the following continuation:
- The target user message and every following active message are moved to backup positions and marked `is_backup = 1`.
- Tool events associated with the moved request IDs are also marked as backup.
- A replacement user message is inserted as a new database message row with a new DB ID and client message ID.
- Any previous backup is replaced, so the database retains one recoverable pre-edit continuation.

When the backup is restored:
- The currently active replacement continuation from the backup start position onward is deleted, together with its active Tool events.
- Backup Tool events are made active.
- Backup messages are moved back to their original position range and marked active.
- The backup marker is removed.

Thus backup restoration changes the active source history as a unit. A derived context based on the edited continuation must not remain active after restoration unless its source coverage is revalidated against the restored messages and Tool protocol.

#### Exact prior-turn eligibility rules

`get_context_messages_for_turn()` validates the selected client message IDs, requires unique IDs in conversation order, and requires the current user message ID to be the final selection.

For each selected user message:
- The current user message is included directly, even though its assistant outcome has not yet been persisted.
- An earlier user message is paired with an assistant message found by its request ID / linked request IDs, or by the fallback assistant client ID `assistant-<user-client-message-id>`.
- If multiple matching assistant messages exist, the method checks them in reverse order and uses the first eligible pair.
- Earlier selected user messages without a persisted eligible assistant outcome are omitted. This is intentional queue-time behavior: unanswered earlier prompts do not leak into a later request's context.

The eligibility helper has these exact outcome rules for a user/assistant pair:
- **No matching assistant message:** omit the earlier user turn.
- **Assistant status `incomplete`:** omit both user and assistant.
- **Assistant status `interrupted`:** omit both user and assistant, even if a partial-text field exists.
- **Assistant status `failed` or `cancelled` with no non-empty `partial_text`:** omit both.
- **Assistant status `failed` or `cancelled` with non-empty `partial_text`:** retain the user message and replace the assistant content with that partial text.
- **Normal assistant content:** retain the user message and assistant response text.
- An assistant message with no non-empty resulting text is omitted.

This means "failed/interrupted responses may contribute partial text" needs a precise qualification: failed/cancelled outcomes with partial text are retained; interrupted outcomes are excluded by the current pair-selection rule.

The branch-prefix helper applies the same eligibility normalization when constructing a branch prefix. It excludes unanswered/incomplete turns, converts eligible failed/cancelled/interrupted assistant records to their partial text where applicable, and excludes empty assistant text. In the actual pair-selection path above, interrupted pairs are filtered before that conversion can preserve them.

#### Tool protocol persistence versus Tool event records

Native Tool protocol is persisted on the assistant message in the dedicated `tool_protocol_json` field, not as ordinary user-visible assistant text and not by replaying the `tool_events` table.

The stored protocol validator currently requires an ordered list of assistant and Tool messages:
- Each assistant protocol entry has `content: null` and exactly one function Tool call, including its call ID, function name and serialized arguments.
- Each Tool entry has a non-empty `tool_call_id` and non-empty string content.
- The serialized protocol is capped at 1 MiB.
- Protocol data may be attached only to an assistant message.

During context reconstruction, `_prepare_queued_conversation_context()` inserts each selected assistant message's persisted Tool protocol entries into the structured inference message list immediately before that assistant's ordinary content. It validates that entries have assistant or Tool roles. This restores the Tool exchange as model context while keeping the canonical assistant response separately represented.

For native calls generated during the current turn, the API accumulator records the assistant Tool-call entry and matching Tool result entry as a pair. Pending approval calls are held separately until their outcome is resolved; only then is the completed pair added to the protocol accumulator. This avoids persisting an unresolved call as though it had a completed result.

The `tool_events` table serves a different purpose: it records durable operational state for a Tool action (pending, awaiting approval, running, completed, failed, interrupted, and related lifecycle transitions), arguments, result/error and request association. It is filtered by its own backup flag and is not the canonical structured Tool protocol fed to inference. A failed/interrupted Tool action can still have a completed assistant-call/Tool-result protocol pair whose Tool content encodes the failure outcome.

#### Derived-context coverage implications

A summary or other derived context must reflect the *effective selected inference history*, not merely the active transcript's latest message ID:
- Selection is client-message-ID based and can be a subset of active turns.
- Earlier pending turns are deliberately omitted until an eligible assistant outcome exists.
- The current user message is included before its assistant outcome exists.
- Failed/cancelled turns with partial text can enter context in normalized text form; incomplete and interrupted turns are omitted by the current selection rule.
- Persisted Tool protocol is part of inference context and must be covered together with the assistant message it belongs to. Operational Tool events alone are not a substitute.
- Backup/restore switches which message and Tool-event continuation is active.
- A selected historical image can cause its owning user message to be re-included even when that turn was not in the original selected client-message list (see 9.28).

A durable coverage representation therefore needs to distinguish at least the source conversation, the exact selected/active message revisions, assistant outcome normalization, associated persisted Tool protocol, and any selected attachment/document material. The current source does not establish a single scalar watermark that can represent all these dimensions.

No schema, summary policy, or production implementation is selected. This section records the current selection semantics for the later Context Management contract.

### 9.30 Persisted turn outcomes and restart reconciliation

Additional relevant betterVRAMd source:
- `vramd/api/server.py`: `_finish_persistent_conversation_turn()`, `_persist_conversation_request()`, and `_reconcile_conversation_turns()`.

#### Final assistant outcome persistence

For a completed request, the API persists ordinary assistant text (and reasoning content when present). If the result is classified by `_is_incomplete_chat_result()` as ending before a final answer, the stored outcome is changed to status `incomplete` with an explanatory error.

For non-completed terminal outcomes, the assistant message content is a structured object containing:
- terminal status,
- error detail,
- `partial_text` from the generated result (or empty text if unavailable),
- reasoning content.

Generation metadata is persisted only for completed responses. This status-bearing content is what the database selection helper later normalizes or excludes according to the rules in 9.29.

#### Native Tool-call requests are intermediate stages, not assistant outcomes

`_persist_conversation_request()` explicitly skips persistence when a terminal scheduler request contains Tool calls or has finish reason `tool_calls`. Such a request is an intermediate stage inside the logical assistant turn, not a final assistant response.

When the final assistant outcome is persisted, the API attaches the accumulated `completed_tool_protocol_messages` from the request-scoped context to the assistant message. This is how multiple native Tool-call/result pairs become part of the one durable assistant turn. Pending approval calls are not added to that completed protocol until their results are resolved.

This confirms that a native assistant turn with multiple Tool rounds is represented canonically as one assistant response plus an ordered Tool-protocol sequence, rather than as one persisted assistant answer per native inference stage.

#### Application restart behavior

At API startup, `_reconcile_conversation_turns()` first marks unfinished Tool events (pending, awaiting approval, or running) as interrupted. These operations are explicitly not resumed after restart.

It then finds persisted user messages that have a request ID but no active assistant outcome:
- If the scheduler still owns a live request, terminal requests are persisted and queued/running requests remain scheduler-owned.
- If no live runtime request exists, the API appends an assistant outcome with status `interrupted` and empty partial text, identifying that the application restarted before completion.

Under the current context-selection rules, these restart-interrupted turns are excluded from later inference context. This prevents a stale pending user prompt or abandoned Tool operation from being replayed as though it had completed.

#### Additional coverage implications

A derived context must distinguish a completed logical assistant turn from its intermediate native Tool stages. It must include the final assistant response and the associated completed Tool protocol as one source unit. It must not treat a scheduler request ending in `tool_calls` as a completed assistant answer.

Startup reconciliation can also change the effective source state by converting previously pending user turns and unfinished Tool events into interrupted records. Any derived context that was prepared while such a turn was still pending must be revalidated after reconciliation; the interrupted turn is not eligible for normal prior-turn context.

No production behavior was changed. This section records the existing persistence and restart semantics only.

### 9.31 Authoritative context refresh occurs at Manager dispatch, before the native Worker turn

Relevant source:
- `vramd/api/server.py`: conversation `/turns` submission path, `_run_queue_worker()`, and `_prepare_queued_conversation_context()`.
- `vramd/core/manager.py`: `_execute_inference()` and its `prepare_request` callback.

The conversation submission endpoint initially constructs a history list from the active conversation messages and passes it into `submit_request()`. It also records the selected client-message IDs, current client-message ID, conversation ID, and image-context selection in request-scoped context.

That initial history construction has its own normalization pass. In particular, its local rule can retain an interrupted assistant's partial text when non-empty. However, the production queue worker passes `_prepare_queued_conversation_context` to `Manager.dispatch_next()` as `prepare_request`. Manager invokes this callback inside `_execute_inference()` before image-workload inspection and before the Worker inference call.

For persistent conversation requests, this callback reloads the active conversation from the database and reconstructs the request using `get_context_messages_for_turn()`. That database helper applies the stricter rules in 9.29, including excluding an earlier interrupted user/assistant pair even if the assistant record contains partial text. The refreshed messages replace the initial queued `request.messages` and native `request.structured_messages` snapshot.

Therefore the initial endpoint-built history is not the final authority for a persistent queued inference. The execution-time database refresh is authoritative for the native Worker request. It also means the selected source can change between submission and execution as earlier queued turns acquire persisted outcomes, provided the original selected client-message IDs still resolve and remain active.

This callback is invoked once for the queued request before `run_model_turn()`; it is not invoked again inside the llama.cpp Tool-result loop. The C++ dispatcher owns later stage message-array updates. This confirms the existing seam: the current API refresh can reconstruct the initial request from canonical history, but it does not prepare the post-Tool-result arrays.

#### Implications

- Context coverage should be based on the execution-time prepared request, not the earlier request body or the endpoint's preliminary history list.
- The effective prior-turn selection policy is the database helper's rule set in 9.29 for persistent queued chats.
- If a derived context is prepared before the request reaches Manager dispatch, its source coverage must be checked against the execution-time active messages and selected IDs.
- The callback's once-per-request timing does not satisfy the requirement to re-evaluate context after each native Tool result. That still requires a native-stage integration contract, as described in 9.12 and 9.19–9.24.

No code was changed. This closes the remaining distinction between endpoint submission history and the actual initial native Worker payload.

### 9.32 Conversation identity is model-independent; model selection is per turn

Relevant source:
- `vramd/db/database.py`: conversation table schema, `create_conversation()`, `get_conversation()`, message schema/mapping, and `get_context_messages_for_turn()`.
- `vramd/api/server.py`: conversation `/turns` submission path and `_prepare_queued_conversation_context()`.

The conversation row stores conversation identity, title, timestamps, and conversation-level UI state. It has no model ID/name field and does not establish a permanent model association.

The selected model is resolved for each submitted turn (explicit request model or current default). The API stores that model in the current user message's `generation_options`, alongside generation parameters. The database message representation returns these generation options per message. The context-selection helper selects user/assistant turns by client message IDs and conversation order; it does not filter historical turns by model.

Consequently, a single conversation can contain turns submitted to different models. The actual inference request is prepared for the current selected model, but its selected history can include messages and assistant outcomes originating from other models.

#### Context-storage implications

- Conversation identity and model identity are separate dimensions.
- A per-conversation derived context may represent selected history spanning multiple source models.
- If summary generation or derived-context preparation is model-dependent, its producing model/version should be recorded as provenance, not mistaken for ownership of the source conversation.
- A model-specific cache/representation must declare whether it covers the entire selected cross-model history or only a subset. It must not silently omit turns merely because their original generation model differs.
- The current source does not establish a one-conversation/one-model invariant. Any future schema or API contract must not assume one.

This is a source finding, not a decision to store one shared summary, one summary per model, or any particular model-provenance schema.

### 9.33 Registered model identity is currently a mutable name/path record, not a durable model ID

Relevant source:
- `vramd/models/registry.py`: `ModelInfo`, registry loading, and registration.
- `vramd/core/manager.py`: model resolution and model registration.

The current registry is keyed by the registered model name. `ModelInfo` stores:
- model name,
- resolved filesystem path,
- file size in bytes,
- format,
- registration timestamp,
- optional mmproj path and capabilities/calibration metadata.

The registry does not currently assign a separate immutable model ID or store a content digest for the GGUF file. Manager resolves inference requests to the registered model name, and the same name is used as the model key for lifecycle and Worker selection.

#### Context provenance implications

The registered model name is a practical current runtime key, but it is not by itself a durable content identity. A model can be unregistered/re-registered under the same name, and a file at the same path can be replaced. The current registry's path and size metadata do not prove that the underlying model bytes are unchanged.

If future derived context or summary generation depends on model-specific behavior, its provenance may need to distinguish:
- registered runtime model key/name,
- model file identity or revision,
- tokenizer/template identity and relevant runtime configuration,
- the model/version used to generate the derived representation.

This does not establish that every context record must be invalidated whenever any model file changes. It establishes only that the current registry does not provide an immutable model identity sufficient to make that decision automatically.

The source also confirms why conversation ID and model identity should not be collapsed into one key: conversations are model-independent (9.32), while the registry's model key identifies a registered runtime model independently of any conversation.

No model registry or context schema changes are proposed.

### 9.34 Persisted reasoning content is not replayed as ordinary conversation context

Relevant source:
- `vramd/api/server.py`: `_prepare_queued_conversation_context()` and initial conversation `/turns` history construction.
- `vramd/api/server.py`: `_finish_persistent_conversation_turn()` and `_persist_conversation_request()`.
- llama.cpp fork: native `dispatch_model_turn()` Tool-stage message reconstruction (see 9.2).

Completed assistant outcomes can persist a structured content object containing both `text` and `reasoning_content`. The current persistent-context reconstruction does not replay the reasoning field:
- For a normal assistant message with a `text` field, the preliminary endpoint history uses only that text.
- The authoritative `_prepare_queued_conversation_context()` uses the database-selected assistant content and builds the ordinary assistant message from the selected content representation; it does not add the persisted `reasoning_content` field to the structured inference message.
- For failed/cancelled/interrupted outcomes, it uses the normalized `partial_text` where the selection helper permits the turn, not the separately stored reasoning content.

Likewise, during a native Tool cycle, the fork accumulates the ordinary text channel and Tool calls into the assistant message replayed after Tool results. The separate streamed reasoning channel is not copied into that next-stage message array (see 9.2).

Thus reasoning can be persisted for display/inspection and included in usage accounting without becoming part of the next inference prompt. The model's next stage receives the selected ordinary conversation text and structured Tool protocol, not the previous private reasoning transcript.

#### Derived-context implications

- A summary intended to replace older inference history should represent the material that the next prompt would otherwise receive, not automatically ingest every persisted assistant field.
- Persisted `reasoning_content` is not currently part of normal replayed context. Including it in a derived summary would change the existing prompt semantics and should be a deliberate product/design decision, not an accidental consequence of reading the full stored content object.
- Tool-call arguments/results remain a separate structured protocol component and must not be conflated with reasoning text.

No persistence or inference behavior was changed.

### 9.35 Current request instructions and Tool definitions are outside durable conversation history

Relevant source:
- `vramd/api/server.py`: `_prepare_queued_conversation_context()`.
- `vramd/core/manager.py`: native Worker payload construction in `_execute_inference()`.
- llama.cpp fork: `tools/server/server-ipc.cpp`, `dispatch_model_turn()`.

The persistent conversation database supplies selected user/assistant turns and their stored Tool protocol. It is not the complete prompt contract for a request.

During authoritative context refresh, `_prepare_queued_conversation_context()` preserves explicit `system` and `developer` messages from the queued request separately from the database-reconstructed conversation messages. It then builds the structured message snapshot from:
1. request-level system/developer instructions,
2. selected canonical user/assistant history (including persisted Tool protocol),
3. any trusted transient Tool-protocol tail associated with an approved continuation.

The native Manager payload separately carries the Tool definitions and generation options. The llama.cpp dispatcher installs the current message array and Tool definitions into the generation request before each chat-completion route submission. The route therefore renders the current Tool definitions with the messages on every inference stage, including Tool resumes.

#### Context Management implications

- A durable conversation summary cannot replace or absorb request-level system/developer instructions. They remain current request inputs and must be included in each stage's budget.
- Tool definitions are not canonical conversation messages and are not part of the persisted Tool-call/result protocol. They are current request configuration, re-applied at every stage and included by the actual chat-template rendering.
- A context-preparation operation must preserve the distinction between canonical conversation history, transient continuation protocol, request-level instructions, Tool definitions, and generation options.
- Prompt budgeting must account for the complete rendered request, not just the summary plus conversation messages. The post-template/post-tokenization native gate described in 9.23–9.25 is where the combined cost becomes authoritative.

No production code or request contract was changed.

### 9.36 Consolidated investigation status and remaining evidence gaps

The source-only investigations recorded in 9.1–9.35 now cover the originally identified P8.2 areas:

- Native model-turn dispatch and repeated Tool-call/result/resume stages.
- Reasoning-channel versus ordinary text replay.
- Per-stage chat-template application, tokenization, MTMD prompt processing, slot admission, context capacity and output-token limits.
- Slot/KV prompt-cache selection and why it is not durable conversation context.
- Multimodal token-list versus model-position accounting, media buffer ownership and rebuild implications.
- Native Tool batch completion, event correlation, IPC threading, cancellation and the possible per-stage preparation/validation gates.
- Existing betterVRAMd Tool event handoff and the reader-thread constraint.
- Canonical conversation selection, edits, backup/restore, branches, deletion, attachment/document identity and active-source coverage.
- Tool protocol persistence versus operational Tool events, final assistant outcome persistence and startup reconciliation.
- The authoritative execution-time context refresh and its difference from the initial endpoint history.
- Model-independent conversation identity, per-turn model selection, and current model-registry identity limitations.
- Request-level system/developer instructions, Tool definitions, generation options and transient Tool continuation context as inputs outside durable conversation history.

#### Remaining evidence gaps (not source-reading blockers)

1. **Currently installed binary provenance.** The inspected fork branch HEAD is `4ca27e05cfe2c465b538eda14729f64eeded150c`. The exact commit used to build the currently installed local executable is not recorded. Source findings describe that fork revision; runtime equivalence remains unverified until the build revision is known.
2. **Model-specific multimodal effective cost.** Source inspection establishes the generic MTMD representation and current server admission metric, but does not establish exact effective position/capacity behavior for every media type and the user's actual loaded model/build. This requires the user's later build/runtime validation or instrumentation; it must not be guessed from text token counts.
3. **Runtime-loaded capacity/configuration.** The native route has access to effective slot capacity and parsed output limits, but the actual values for a particular local Worker instance are runtime facts. They are not inferred from the model registry's training context or from a static config template.
4. **Architecture direction identified; detailed contract and policy remain open.** The review in 9.37 records Option B as the user's leading direction: betterVRAMd owns Context Management and durable derived state, with a per-stage exchange to the custom native Worker. The exact IPC contract, prepared-prompt rebuild behavior, summary generation/update, Tool-result treatment, and output-headroom policy remain undecided.

#### Investigation exit assessment

The source investigation is sufficiently complete to move into **Context Management contract design**, provided the above runtime provenance and model-specific cost limitations remain explicit. The architecture comparison in 9.37 identifies Option B as the leading direction, but does not yet justify implementing an IPC callback or selecting a summary schema.

The contract design should define the boundary between:
- canonical conversation history and its selected source coverage,
- durable derived context,
- per-request/per-stage prepared messages,
- native rendered/tokenized prompt validation,
- transient media buffers,
- current request instructions, Tool definitions and generation options.

Only after that contract is agreed should implementation slices be written. No production changes, builds, tests, model loads, inference, benchmarks, or hardware checks were performed as part of this source investigation.

### 9.37 Architecture comparison: Worker-owned Context Management with native stage exchange is the leading direction

The architecture review compared the three options in 9.18 against the complete native Tool-stage lifecycle and the existing betterVRAMd ownership boundaries.

The user's current preference is **Option B: Context Management remains part of betterVRAMd and the custom llama.cpp Worker participates through an explicit per-stage exchange**. This is the leading direction for the next contract-design step, not yet a finalized IPC or storage specification.

#### Comparative assessment

| Criterion | A. Native-only llama.cpp | B. betterVRAMd Context Management + native stage exchange | C. Move the stage loop to Python |
|---|---|---|---|
| Initial and every Tool-resumed stage | Natural native coverage | Native loop requests preparation at each stage | Python sees every stage |
| Template/tokenizer/MTMD accounting | Direct access | Native route remains authoritative for exact processing and admission | Must call native route for each stage; Python cannot replace its accounting |
| Durable per-conversation derived state | Requires a new persistence/ownership path in llama.cpp or calls back to the app | Stays with betterVRAMd and its conversation database | Stays with betterVRAMd |
| Existing ownership boundaries | Context policy and persistence migrate toward llama.cpp | Worker owns execution; app owns durable state; Scheduler and Toolbox remain unchanged | Native Worker turn orchestration is substantially moved or duplicated |
| Tool batch and output/reasoning semantics | Can preserve current native loop | Can preserve current native loop | Must reproduce or deliberately redesign current native behavior |
| IPC/protocol complexity | Lower app IPC complexity, higher native persistence coupling | Adds a correlated stage exchange and wait/reply lifecycle | Reduces this particular exchange but creates a broader cross-layer orchestration change |
| Multimodal rebuild | Native route has media processing access | Native route retains media buffers and owns reprocessing after revised messages | Python must coordinate native media preparation for each stage |
| Overall change surface | Significant ownership/persistence shift | Focused extension to an existing event/reply architecture | Broadest behavioral and regression surface |

#### Why B currently fits best

1. **The durable source of truth already belongs to betterVRAMd.** Canonical messages, active/backup state, attachments, selected-turn rules, and derived-context persistence all live in the app. Keeping derived context beside that data avoids creating a second conversation-state owner inside llama.cpp.
2. **Worker ownership is preserved.** Context Management can be a Worker-owned capability without making the Manager or Scheduler responsible for prompt policy. The native Worker asks for preparation at the initial stage and after each complete Tool-result batch.
3. **Native processing remains authoritative.** betterVRAMd can decide which structured history representation to prepare, while llama.cpp applies the actual template, tokenization and MTMD processing and reports the runtime capacity/admission metrics.
4. **The existing native Tool loop remains intact.** Tool-call batching, ordered result collection, streaming, reasoning/output budget accounting, and logical-turn completion stay where they currently work.
5. **The IPC pattern is an extension, not a new transport model.** Existing asynchronous Tool-result delivery demonstrates that the native dispatch thread can wait while the main IPC reader receives a correlated reply. The reader-thread callback constraint still requires preparation work to run on a separate consumer/executor.

#### B's costs and conditions that must be designed explicitly

B is not free or automatically safe. The following are contract requirements, not reasons to abandon the direction:

- **Two distinct stages of responsibility:** betterVRAMd prepares structured messages; llama.cpp validates the actual rendered/processed prompt. The app must not claim exact token or media-position accounting from unrendered message JSON.
- **A real per-stage protocol:** correlate the preparation request and reply to the originating IPC request, logical turn, and stage. Define duplicate, stale, malformed, missing, and late replies.
- **Cancellation and shutdown:** a native wait must wake on request cancellation, Worker shutdown, or preparation failure. It must not strand the model-turn thread.
- **Reader-thread safety:** the IPC reader only validates and forwards the event. Context preparation and the reply IPC request must execute outside that reader thread, or its acknowledgement handling can deadlock.
- **Compaction/rebuild semantics:** if prepared messages change, the native route must reapply the template and rebuild token/media processing. Existing route-local media buffers cannot be blindly reused after arbitrary message/media reordering.
- **Canonical coverage validation:** preparation must use the authoritative execution-time selected history and detect changes caused by edits, backup restoration, branch creation, attachment/document changes, or startup reconciliation. Message IDs alone are not sufficient source revision proof.
- **No protocol damage:** complete assistant Tool-call batches and matching Tool results remain ordered and coherent. Context preparation must not truncate arbitrary structured Tool output or split a call from its result.
- **Policy remains undecided:** this architecture does not decide when to summarize, whether to summarize a large Tool result, how much output headroom to reserve, or how summaries are generated and refreshed.

#### Recommended next design boundary

Proceed to define the **Context Management contract and native stage-preparation protocol** around these separate responsibilities:

1. betterVRAMd Worker-owned Context Management receives the authoritative request context and source-coverage information, then returns a prepared structured message representation for the current stage.
2. The native dispatcher invokes this preparation for the initial stage and after each complete Tool-result batch.
3. The native route applies the active template and processes text or multimodal content.
4. Before task submission, the native path reports actual processed-prompt metrics and effective slot capacity. betterVRAMd Context Management applies the agreed usable-budget/headroom policy; llama.cpp independently enforces its hard runtime prompt limit.
5. If the prepared representation must change after validation, the route rebuilds from structured messages and repeats native processing. The retry/rebuild loop, media ownership, and attempt bound must be explicit.

This is a proposed responsibility split for contract design, not an implementation-ready protocol. The exact request/reply payload, storage schema, summary policy, and rebuild behavior remain open.

No production code, database schema, IPC implementation, tests, builds, or runtime behavior were changed or validated in this architecture review.


### 9.38 Concrete IPC mechanics for a per-stage Context Management exchange

The following findings are from direct inspection of the current betterVRAMd branch `vmm-sleep-wake` and llama.cpp fork branch `bettervramd-vmm`. They describe the current transport and the narrow extension point; they do not implement or finalize the new command/event schema.

#### 9.38.1 Existing transport and request multiplexing

Relevant source:
- betterVRAMd: `vramd/worker/ipc.py`
- betterVRAMd: `vramd/inference/llama_cpp.py`
- betterVRAMd: `vramd/core/manager.py`
- betterVRAMd: `vramd/api/server.py`
- betterVRAMd: `vramd/worker/turn_registry.py`
- llama.cpp fork: `tools/server/server-ipc.cpp`
- llama.cpp fork: `tools/server/server-ipc.h`
- llama.cpp fork: `tools/server/server-ipc-events.cpp` / `.h`

The main channel is an inherited connected POSIX AF_UNIX `SOCK_STREAM`. Each message is a four-byte big-endian payload length followed by UTF-8 JSON. Both sides enforce a 32 MiB frame ceiling. The request envelope is versioned and carries a positive request ID, command, and object payload. Python allocates monotonically increasing request IDs and keeps a pending-request entry for each outstanding command.

The C++ main reader accepts framed requests and dispatches ordinary commands on independent detached threads. Outbound frames are serialized by a write mutex, so events and responses from concurrent dispatchers cannot interleave their frame bytes. Responses and events carry the originating request ID. The Python reader uses that ID to find the pending request and dispatch its event callback or complete its waiter.

The `model_turn` request remains pending for the full logical assistant turn. C++ emits `turn_event` frames associated with that request ID; each event currently carries `turn_id` and a monotonically increasing per-turn `sequence`. The final ordinary response completes the Python `request_model_turn()` waiter. A separate `tool_result` command uses its own IPC request ID while carrying `turn_id` and `tool_call_id` in its payload.

The independent cancellation socket is not a second request/reply channel. It carries only an eight-byte big-endian originating request ID. C++ records cancellation against that ID and wakes pending Tool-result waits. It should remain dedicated to cancellation; Context Management replies belong on the main framed channel.

#### 9.38.2 Existing thread and wait topology

- C++ `run()` is the main socket reader. It dispatches ordinary requests independently, allowing it to receive a reply while another dispatcher is waiting.
- C++ `dispatch_model_turn()` runs on a separate dispatcher thread. Its Tool-result wait uses a pending-turn map, mutex, and condition variable.
- C++ `run_control()` independently receives cancellation IDs. Cancellation notifies the same condition variable used by the Tool-result wait.
- C++ shutdown sets the stopping state, notifies pending-turn waiters, shuts down both sockets, terminates the server context, and waits for active detached dispatchers to finish.
- Python `WorkerIPCClient._reader_loop()` is the sole reader for the main socket. `_dispatch_response()` invokes event callbacks synchronously on that reader thread.
- Manager's native turn relay and API's `emit_turn_event()` are deliberately transport-only. The API callback enqueues a stream event; the queued stream-consumer thread performs Toolbox work and submits Tool results.
- Python can issue multiple IPC requests concurrently. A separate consumer/executor can submit a reply command while the original `model_turn` request remains pending; the reader continues receiving and correlating both requests' responses.

**Critical constraint reaffirmed:** a Python event callback must not synchronously call `WorkerIPCClient.request()` and wait for its response. That response can only be dispatched by the same reader thread currently executing the callback. Context Management must run on a separate consumer/executor, which then sends the reply command.

#### 9.38.3 Narrow protocol extension supported by the current transport

The existing transport supports the required request/reply pattern without adding another socket:

1. C++ emits a Context Management stage event as an event frame associated with the still-pending `model_turn` request ID. Its data must carry the existing `turn_id`, a distinct `stage_id`, and the stage sequence/provenance needed by the app.
2. Python validates the event envelope on the reader thread and forwards/enqueues it without doing Context Management work there.
3. A separate API/Worker consumer handles the event and performs Context Management using the selected Worker.
4. That consumer sends a new ordinary IPC command on the main channel. The command carries `turn_id`, `stage_id`, and a typed decision/result. Its IPC request ID is independent from the original `model_turn` request ID.
5. C++ dispatches the reply command independently, validates that the referenced turn and stage are still pending, stores the result in Context-Management-specific pending state, and notifies the waiting native stage thread.
6. The native stage thread validates and consumes the result, then either continues, rebuilds/reprocesses a revised candidate, or fails the stage. The original `model_turn` request eventually returns its normal final response.

The pending Context Management exchange must have its own state/map keyed by logical turn and stage. Do not overload the Tool-call ID/result map: Tool outcomes and context decisions have different identities and semantics. The original IPC request ID remains available from the pending turn and remains the cancellation identity.

A per-turn sequence orders emitted events but should not be overloaded as the only reply identity. A distinct stage ID is required so delayed, duplicate, stale, or out-of-order replies cannot be applied to another preparation stage. The stage ID is ephemeral protocol correlation, not a new conversation or message identity.

#### 9.38.4 Cancellation, shutdown, and error requirements

The new native wait should follow the existing Tool-result wait lifecycle:
- Wake on a valid stage reply.
- Wake and fail if the originating request is cancelled.
- Wake and fail if the Worker is stopping or the peer disconnects.
- Wake and fail if the logical turn is ended.
- Reject unknown turns/stages, duplicate replies, malformed decisions, and late replies without modifying another pending stage.
- Keep Context Management pending state separate from pending Tool results and clean it up with the logical turn.

The current native Tool-result wait has no independent timeout; it relies on reply, cancellation, shutdown, or turn teardown. Do not introduce an arbitrary timeout as part of this investigation. The Python consumer must guarantee that every accepted stage event reaches a terminal reply, including a structured failure reply when Context Management raises or cannot prepare a candidate. Otherwise the native thread can remain waiting while the IPC channel itself remains healthy. The failure path for a consumer that dies after enqueueing but before replying still needs explicit design.

C++ shutdown already notifies the turn condition variable and waits for active dispatchers. A new stage wait must participate in this wakeup and cleanup behavior. The Python IPC reader's channel-abort path wakes all outstanding Python request waiters, but an application-level consumer failure does not automatically notify the C++ stage waiter; that is a distinct failure case to address.

#### 9.38.5 Protocol boundary and unresolved integration point

The current source supports an event plus independent reply command. It does not yet support Context Management event types, reply commands, stage state, or validation. Python currently accepts only `status`, `text_delta`, `reasoning_delta`, and `tool_call` as `turn_event` types. The C++ dispatcher currently recognises `tool_result` and `model_turn` plus the existing ordinary commands.

The most promising integration point remains the native route's pre-task-submission validation gate, after the actual template and text/MTMD processing has produced the candidate prompt accounting and before the task is queued. At that point llama.cpp can report authoritative runtime facts; betterVRAMd can decide whether to accept, revise, or fail. If revised messages are returned, native code must rebuild the route request and repeat template/media processing and measurement before submission.

This gate is inside the native route invoked synchronously by the model-turn dispatcher. The main IPC reader remains independent and can dispatch the reply while the route thread waits. Before adopting this integration, inspect the route's lock/resource lifetime at the gate and verify that a same-Worker summary inference can be submitted concurrently while the candidate stage is waiting. The route must not hold a slot or another resource that prevents the summary request from running.

No implementation decision is made here about the exact decision payload, stage state machine, or whether the native gate performs one or multiple exchanges per candidate. Those remain the next contract-design questions. The existing transport is sufficient; no new channel or broad Worker redesign is indicated.


### 9.39 Route validation gate and same-Worker summary inference feasibility

Relevant fork source:
- `tools/server/server-context.cpp`: `server_routes::post_chat_completions`, `handle_completions_impl()`, `server_routes::create_response()`, and `server_res_generator`.
- `tools/server/server-http.h`: `server_http_req`.
- `tools/server/server-ipc.cpp`: synchronous invocation of `routes.post_chat_completions()` from `dispatch_model_turn()`.

The chat route first parses the OpenAI-compatible body with `oaicompat_chat_params_parse()`, producing the rendered prompt, chat session and media buffers. `handle_completions_impl()` then:
1. Creates a response generator.
2. Processes the rendered prompt through the actual text-tokenization or MTMD path into `server_tokens`.
3. Builds the `server_task` objects, including parsed generation parameters and the processed token representation.
4. Calls `rd.post_tasks()`, after which the request waits for task results.

There is therefore a concrete pre-submission point after actual prompt processing and task construction but before `rd.post_tasks()`. At this point the route has the candidate's actual native prompt representation and parsed output parameters. The task has not yet been submitted to the scheduler/slot queue.

The response generator constructor calls `queue_tasks.wait_until_no_sleep()` and retains an in-flight awake reference until response destruction. This is a server lifecycle/awake reference, not a reserved inference slot. The inspected path does not acquire a llama slot before `rd.post_tasks()`. The candidate's local rendered prompt, processed `server_tokens`, chat session and media buffers remain alive on the route stack while it waits.

**Same-Worker summary inference appears feasible at this gate:** while the candidate route waits before task submission, the C++ main IPC reader can dispatch a separate ordinary `chat_completion` request on another dispatcher thread. That summary request can pass through the same Worker/server and compete for the normal slot scheduler; the waiting candidate has not reserved a slot. The summary request can therefore use the already-loaded Worker model without loading or waking another model.

This is a source-based feasibility conclusion, not yet a runtime-verified guarantee. Before implementation, confirm that no additional lock/resource held by the route or its response generator blocks a concurrent request, and consider the case where all slots are occupied by unrelated in-flight work. The summary request must be a deliberately constrained internal inference request with no Tools and a bounded generation budget.

#### 9.39.1 Revised-candidate handling is not a trivial in-place mutation

The current route boundary matters:
- `post_chat_completions()` parses the original JSON body and calls `oaicompat_chat_params_parse()` before entering `handle_completions_impl()`.
- `handle_completions_impl()` receives parsed `data`, rendered prompt and media buffers, not a ready-made API for replacing the original structured message array.
- The task's processed token representation is derived from the rendered prompt and media inputs.

Therefore, if Context Management returns revised structured messages after native measurement, the implementation must explicitly return control to a layer capable of rebuilding the original chat request and rerunning `oaicompat_chat_params_parse()`, template rendering, media processing and tokenization. Mutating only the existing task's token list or reusing its media buffers would be incorrect.

A likely integration shape is a route-level retry/result contract: the pre-submission gate returns a typed internal `revise` outcome with replacement structured messages to the native model-turn dispatcher; the dispatcher updates `generation["messages"]` and invokes the chat route again. The route must distinguish this internal outcome from an ordinary user-visible HTTP error. The exact mechanism remains open.

#### 9.39.2 Request correlation available at the gate

`server_http_req` already carries `ipc_request_id` and a reference to `should_stop()`. It does not currently carry a Context Management callback. A narrow extension can pass a callback or equivalent context-validation interface from `dispatch_model_turn()` into the chat route, allowing the route to report its processed candidate metrics and wait for a decision without giving the route ownership of the IPC socket.

The callback must preserve the originating request ID, logical turn ID and distinct stage ID. It must observe `should_stop()` and Worker shutdown. The IPC reader remains independent and handles the reply command while the route/model-turn thread waits.

The source supports the required scheduling shape, but exact placement of the callback, internal revise result representation, and re-entry strategy must be designed before implementation. No production code change is authorized by this investigation.
