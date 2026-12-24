# Context Management Architecture (TEMP)

**Status:** Proposed architecture for review. This document defines the intended Context Management subsystem; it does not claim that the subsystem or any proposed behavior is implemented.

**Related implementation plan:** [Context Budgeting and History Compaction](CONTEXT_BUDGETING_TEMP.md)  
**Roadmap:** Priority 8 — Conversation context management and history compaction (see [ROADMAP.md](ROADMAP.md)).  
**Branch:** `vmm-sleep-wake`

## 1. Purpose

Context Management should be a dedicated application subsystem responsible for preparing the information supplied to a model for each inference request.

Its purpose is broader than detecting token overflow or deleting old messages. It should construct a useful, coherent, model-compatible inference context from the durable conversation record and current execution state, while respecting the selected model's context capacity and the generation reserve.

The guiding principle is:

> Preserve the conversation; manage the representation supplied to the model.

A model's finite context window should not force betterVRAMd to destroy or irreversibly shorten the user's conversation history. The system should retain the canonical record and derive a bounded inference representation from it.

This subsystem is a foundation for reliable long-running conversations and multi-step Tool workflows. Tool execution increases the amount and structural complexity of context during a single assistant turn, so Tool-aware budgeting is a core architectural requirement, not a later optional integration.

## 2. Core distinction: conversation history vs inference context

These are separate concepts and must remain separate in storage, APIs, and runtime behavior.

### 2.1 Canonical conversation history

The canonical conversation history is the durable record of what happened in a conversation. It includes, as applicable:

- User messages and attachments or attachment references.
- Assistant messages, including messages that contain Tool calls.
- Tool-call identifiers, names, arguments, and protocol metadata.
- Tool results and their association with the corresponding calls.
- Turn outcomes, continuation state, and other persisted conversation metadata.

Context compaction must not destructively rewrite this record. The original messages and Tool results remain available for history display, recovery, future context reconstruction, and auditing.

### 2.2 Inference context

The inference context is a derived, request-specific representation assembled for one model inference submission. It may contain:

- Required system and developer instructions.
- Model- and request-specific formatting or response instructions.
- Tool definitions and protocol material when Tools are enabled.
- The current user request and required current-turn messages.
- Recent original conversation messages.
- Summaries or selected older information derived from earlier conversation history.
- The active assistant/Tool exchange when resuming a pending assistant turn.
- Relevant multimodal inputs and their model-specific representation.

It is rebuilt and budgeted for each inference submission. It is not itself the canonical conversation record.

The same conversation may produce different valid inference contexts for different models, context capacities, enabled Tools, or stages of a multi-step turn.

## 3. Subsystem responsibility and boundaries

Context Management should be a distinct subsystem with a narrow contract. It owns context preparation, not model execution or conversation lifecycle.

**Ownership direction:** Context Management should live within the Worker boundary. A Worker represents the selected model at runtime, so it is the natural owner/orchestrator of model-specific context preparation. The Worker invokes Context Management for each conversation it serves, while Context Management keeps each conversation's working context isolated. A Worker serving multiple chats must never allow one chat's summary, messages, or active Tool state to leak into another chat.

"Worker-owned" describes runtime ownership and orchestration; it does not mean that derived context data must exist only in Worker memory or disappear when a Worker sleeps, wakes, or is recreated. Durable context state belongs in separate persistent storage behind a clear contract.

### 3.1 Responsibilities

- Assemble the logical input required for the next inference.
- Resolve the effective context capacity for the selected model/worker.
- Account for the fully formatted request using the model-compatible tokenizer and chat-template path.
- Allocate the input budget after reserving generation capacity and any configured safety margin.
- Select and order original messages, summaries, and other eligible context material.
- Compact eligible older history when required.
- Preserve coherent Tool protocol exchanges and active-turn state.
- Validate the final prepared request before it reaches the model backend.
- Return accounting and compaction metadata for diagnostics and tests.
- Fail before backend submission when mandatory content cannot fit safely.

### 3.2 Explicit non-responsibilities

Context Management must not:

- Own model loading, sleeping, waking, worker selection, or scheduling.
- Execute Tools, grant Tool permissions, or decide whether a Tool call is authorized.
- Replace or mutate canonical conversation history as a side effect of compaction.
- Become a second conversation database or a second owner of pending-turn state.
- Assume all models share the same tokenizer, chat template, context capacity, or multimodal accounting behavior.
- Silently discard current instructions, the current user request, or active Tool state to force a request to fit.
- Inject Library or external content automatically. Any future retrieval system needs its own explicit design, provenance, permission, and context-budget contract.

### 3.3 Existing ownership boundaries remain authoritative

- Manager continues to receive API/UI/CLI requests and submit work to Scheduler.
- Scheduler continues to choose Workers and own automatic sleep/wake decisions.
- Worker continues to own the model inference process, streaming, Tool wait, and same-turn continuation.
- Toolbox continues to execute authorized Tools separately.
- Context Management prepares the inference input requested by the Worker. It does not take over the Worker, Scheduler, Manager, or Toolbox responsibilities.

The implementation should be placed at the narrowest shared inference-preparation boundary that covers every model submission. The exact module and call site must be established by the implementation investigation, not assumed in advance.

## 4. High-level data flow

For each inference submission:

1. Worker identifies the conversation and the current execution stage.
2. Context Management receives the canonical conversation material needed for that submission, the active-turn state when applicable, enabled Tool definitions/protocol, request options, and selected model/runtime metadata.
3. It assembles a candidate inference context.
4. It resolves the effective context window and generation reservation.
5. It formats/tokenizes or otherwise accounts for the complete request using the same model-compatible path used by inference.
6. If necessary, it applies safe context-selection or compaction strategies.
7. It validates the final formatted request against the input budget.
8. It returns the prepared request plus accounting/compaction metadata.
9. Worker submits the prepared request to the model backend only after successful preflight.

The preparation pipeline must run independently before the initial inference and before every resumed inference after a Tool result. It also covers retries, edits, regenerations, and any other path that submits a model request.

The Worker owns the orchestration of this cycle. Context Management is invoked both before the first inference and again after each Tool result, before the Worker submits the resumed inference. It is not a one-time preprocessing step at the start of a chat turn.

```mermaid
flowchart TD
    W[Worker] -->|prepare initial or resumed context| C[Context Management]
    C -->|prepared request| I[Inference backend]
    I -->|assistant response or Tool call| W
    W -->|Tool call| T[Toolbox]
    T -->|Tool result| W
    W -->|prepare updated context for resume| C
```

The Tool branch forms a loop: after each Tool result, the Worker returns to Context Management to rebuild and re-budget the updated inference context before the next inference submission. This repeats for every Tool-call/result cycle in the same assistant turn. Toolbox executes the Tool; it does not prepare or budget the model context.

## 5. Context material and preservation classes

Context items should be classified by their role and whether they can be compacted or omitted.

### 5.1 Mandatory material

Examples include:

- Required system/developer instructions.
- Required protocol and formatting constraints.
- Current user request.
- Messages and protocol state necessary to continue the active assistant turn.
- Tool-call/result relationships needed to keep the request valid.
- Required multimodal payload references or model inputs.

Mandatory material is not a first-line compaction target. If mandatory material alone exceeds the available input budget, preflight must fail with a clear actionable error.

### 5.2 Recent verbatim material

Recent completed conversation turns should normally remain in their original form, subject to the budget. The exact recent window may be adaptive and model/context dependent.

Verbatim retention is valuable for exact wording, references, code, identifiers, corrections, and details that summaries may lose.

### 5.3 Derived summaries

Summaries are compact derived representations of older conversation material. They can preserve useful continuity without resending every original message.

Potential summary levels include:

- A compact conversation-level summary for broad continuity.
- Section or episode summaries for distinct topics or phases of work.
- More detailed summaries for older sections that are relevant to the current request.
- Explicit retained decisions, constraints, unresolved tasks, and important facts with provenance.

These are candidate design capabilities, not a requirement to implement every level in the first slice.

A summary must remain distinguishable from original user/assistant messages. It must not be presented as a verbatim quote or as a fact with stronger certainty than its source supports.

### 5.4 Selectively included older material

Older original messages or detailed summaries may be included when relevant to the current request, rather than relying only on a single rolling summary.

Selection must be bounded and must not silently inject unrelated conversation or Library content. The first implementation may use simple recency-based compaction; relevance-based selection can be added when its retrieval and provenance behavior is specified and tested.

### 5.5 Tool material

Tool definitions, assistant Tool-call messages, Tool results, and protocol metadata are context-bearing material. They need explicit accounting and preservation rules. Tool results may be large and may contain structured data that cannot safely be truncated as plain text.

## 6. Context management strategies

Context Management should support multiple strategies rather than treating truncation or summarization as the universal solution.

### 6.1 Budget allocation

The effective context capacity is established when the model is loaded. It is a property of the loaded model/runtime configuration, including llama.cpp context and KV-cache allocation and the effective per-slot capacity. It does not change from one inference request to the next while that loaded configuration remains in place. Context Management must treat the reported effective capacity as a runtime fact; it must not attempt to resize or reinterpret the loaded context.

The usable input budget is calculated for each inference stage from that fixed effective capacity, the applicable request's output-token reserve, and a configurable safety margin:

`usable_input_budget = effective_context_capacity - effective_output_reserve - ceil(effective_context_capacity * safety_margin_percent / 100)`

The safety margin is a percentage of the effective loaded context capacity, not a fixed token count. It reduces the app's usable budget and does not alter llama.cpp's hard context limit. Its default and supported range remain to be decided.

The output reserve may vary by request and must follow the actual runtime semantics of the generation settings. In particular, Context Management must establish whether `max_tokens` and `max_thinking_tokens` are overlapping, additive, or otherwise accounted for by the active backend. It must not double-count thinking capacity or assume that the two values can simply be added. Native runtime measurements and enforcement remain authoritative.

The budget must account for the actual fully formatted request, including message framing and template overhead, Tool definitions/protocol, and multimodal content. A count of visible message text alone is insufficient. Where multimodal accounting exposes both server token-list size and model-position information, keep those metrics distinct rather than treating them as interchangeable.

The accounting result should make clear:

- Effective context capacity reported for the loaded model/slot.
- Applicable reserved generation capacity and how it was derived.
- Configured safety margin percentage and its token equivalent.
- Final input token/accounting cost, with modality-specific metrics identified.
- Remaining headroom.
- Which compaction or selection actions were applied.

The exact output-reserve derivation remains an implementation/design dependency to verify against current configuration and runtime behavior. The effective context capacity itself is not a per-request tuning variable.

### 6.2 Recent-message retention

Recent-history retention is a policy choice rather than a single hard-coded rule. The initial design should support two policies:

1. **Maximum context:** Retain as many recent complete eligible turns verbatim as the available input budget permits. Older eligible turns are compacted or omitted first. The budget determines how much recent history survives.
2. **Protect recent turns:** Protect a configurable number of the latest completed eligible exchanges for verbatim retention. Older eligible turns are compacted or omitted first. If the protected exchanges cannot fit after older history has been removed or compacted, fail clearly rather than silently dropping protected exchanges.

The protected count applies to completed eligible exchanges, not the current unfinished turn. The current user request and active-turn additions already have their own mandatory preservation rules.

Both policies preserve the same invariants: canonical history is never modified, current-turn material remains intact, active Tool-call/result exchanges remain coherent, and the final formatted request is re-accounted after each change. The setting changes only how much recent completed history is preferentially retained.

The default policy and default protected count remain to be decided.

### 6.2.1 Context Management settings principle

When multiple reasonable behaviours have meaningful user-visible trade-offs, expose the choice as a Context Management setting rather than burying it in implementation logic.

This principle does not make every internal detail configurable:

- **User-facing policies** are candidates for settings when users may reasonably prefer different trade-offs.
- **Invariants and safeguards** remain unconditional and cannot be disabled by settings. Examples include preserving canonical history, keeping active Tool protocol coherent, and respecting the native hard context limit.
- **Implementation strategies** remain internal when they can change without altering the user's chosen behaviour or guarantees.

Maintain a candidate settings register while the architecture is being designed. Record the behaviour, available choices, trade-offs, scope, and any unresolved default. Final setting names, UI placement, persistence, and defaults can be settled when the policy set is clearer.

### 6.3 History summarization

Summarize older completed conversation sections into compact representations. Summarization should preserve information useful for future work, including:

- User-stated goals and constraints.
- Decisions and their rationale.
- Important names, paths, identifiers, and technical facts.
- Work completed and verified outcomes.
- Unresolved tasks and next steps.
- Corrections to previous assumptions.
- Relevant references to source messages or artifacts.

A summary should distinguish confirmed facts from hypotheses, plans, and unresolved questions. It should preserve chronology or supersession where later corrections replace earlier information.

Summarization itself may require model inference. If so, that summarization request must also be budgeted, bounded, and protected against recursion or repeated compaction loops. The architecture must not assume summarization is free or that it can always be performed by the same model under pressure.


#### 6.3.1 Summaries are an optional inference-preparation optimisation

Canonical active Chat history is always the source of truth. A saved summary is a derived optimisation that can make preparation of a later inference request faster; it is not required state for a Chat and is never a prerequisite for inference.

Context Management prepares context whenever a message is submitted for inference in that Chat. During that preparation:

- Reuse a saved summary only when its source manifest proves it is valid for the authoritative active-chat snapshot.
- If no summary exists, or the saved summary is stale, unavailable, or cannot be verified, prepare the request from canonical Chat history using the available request-time selection and compaction strategy. Do not block inference waiting for a durable summary.
- Summary generation or refresh is optional work performed only when context pressure makes a summary useful during request preparation. It must not be required to complete the current message-to-inference operation.
- Context Management runs inside the selected Worker, so the model is already loaded for the inference request. If summarisation is needed, it uses that Worker model; it does not load or wake another model.
- A Chat may operate indefinitely without a saved summary. Summaries are not continuously maintained merely because a Chat changes.
- If summary work occurs during Tool continuation, it uses the pinned canonical snapshot plus the transient active-turn additions. The final assistant outcome is picked up on the next inference preparation.
- Backup/restore invalidates the saved summary after the database transition commits. The next inference rebuilds from canonical history and summarises only if context pressure requires it.

Summary work is part of demand-driven request preparation, not a separate background maintenance job. It must not trigger model loading/waking or interrupt the active inference/Tool continuation. Correctness never depends on a saved summary existing.

#### 6.3.2 Progressive, oldest-first compaction

Compaction is triggered only when the fully prepared inference request exceeds its usable context budget. Since the previous inference completed without requiring a summary, the recent tail of canonical history, including the previous assistant outcome, should be preserved initially rather than proactively summarised.

The preparation strategy is progressive:

1. Measure the complete candidate request, including the current user message, request instructions, and any active-turn additions.
2. If it fits, submit it without generating or updating a summary.
3. If it does not fit, compact the oldest eligible complete canonical turns first, retaining the newest completed turns verbatim.
4. Rebuild and remeasure the candidate after each compaction step. Stop as soon as it fits with the required headroom.
5. If older history has been compacted and the candidate still exceeds the budget, progressively extend compaction towards the recent tail. The previous assistant outcome and other recent turns may therefore be compacted, but only when necessary.
6. If the portion requiring compaction is too large for one bounded summarisation input, divide it into ordered chunks at complete eligible turn boundaries and summarise/merge those chunks hierarchically. Chunking is an implementation technique used only when required by the size of the material being compacted; it is not a mandatory first step or a reason to summarise the entire Chat.
7. Rebuild and remeasure after every structural change. Stop at the first candidate that fits.

The current user message and active-turn additions, including coherent Tool-call/result exchanges, remain intact and are not ordinary history-compaction candidates. If mandatory content cannot fit even after all eligible canonical history has been compacted, fail preparation clearly before inference submission.

This policy minimises information loss and summarisation work: compact only enough history to satisfy the current request, preserve the recent tail as long as possible, and never process older history merely because it exists.

### 6.4 Hierarchical and selective history

Hierarchical chunk summarisation is a bounded fallback when the specific portion selected for compaction is itself too large to summarise in one operation. It is not the default preparation strategy: Context Management first attempts the smallest oldest-first compaction that can recover the required budget, expanding towards the recent tail only when necessary.

A future strategy may maintain compact top-level summaries plus more detailed summaries for older sections, allowing Context Management to select additional detail when a task requires it. This is separate from the initial progressive compaction policy and is not required for its first implementation.

The first implementation should not require a full vector database, embeddings, or automatic Library retrieval. Start with deterministic, inspectable structures and add semantic retrieval only through a separately designed capability.

### 6.5 Tool-result summarization

Active-turn Tool results use the same summary contract as completed historical Chat material. This is one shared reduction mechanism, not a separate Tool-result truncation or reduction strategy.

The source lifecycles remain distinct:

- Historical summaries represent ordered, complete, eligible canonical Chat turns and follow the durable per-conversation summary lifecycle.
- Active Tool-result summaries represent completed Tool results accumulated in the pending assistant turn. They are transient stage-preparation material and are not historical Chat summary coverage until the logical assistant turn completes and becomes canonical history.

For active Tool results:

- Summarize only complete, available Tool results. Do not represent pending, incomplete, failed, or unavailable outcomes as successful completed results.
- Keep each result traceable to its exact Tool call/result identity. Preserve call IDs, Tool identity, result association, status, ordering, and all protocol structure required to resume the pending turn.
- The model-facing result content may be represented by a validated summary when context pressure requires it. The original complete result remains unchanged in its existing execution/turn state and is never replaced as the source of truth.
- Apply the same summary representation, provenance, fidelity, bounded-generation, validation, and failure guarantees defined for historical summaries. Do not create a second Tool-specific summary contract.
- Summary generation uses the already-awake selected Worker model and is bounded as inference work. It does not load or wake another model and cannot recursively trigger unbounded summarization.
- Rebuild the complete candidate and re-run native template, multimodal processing, and measurement after each representation change.
- A later stage that requires more detail must prepare that detail from the preserved original result using the same bounded summary mechanism. No model-callable retrieval Tool or separate retrieval subsystem is introduced by this policy.
- If a valid summary cannot be produced, retain the original result representation and continue with the established history-compaction fallback. If mandatory active content still cannot fit, fail before inference submission.

A Tool-result summary remains associated with the pending logical assistant turn through its pause/resume stages. It does not alter Toolbox execution, canonical persistence, or the active Tool protocol. Once the assistant turn completes, its persisted Tool-call/result history becomes eligible for the ordinary historical summary lifecycle under the same shared contract.

### 6.6 Redundancy reduction

Avoid including duplicate instructions, repeated Tool descriptions, or content already represented by a reliable summary when the request protocol permits their omission. Do not deduplicate merely because two messages look similar; repeated user corrections or repeated Tool results may have distinct meaning.

### 6.7 Strategy ordering

A conservative initial strategy should:

1. Preserve mandatory instructions, the current request, and active-turn protocol state.
2. Preserve the newest completed turns verbatim.
3. Compact the oldest complete eligible history first.
4. Use existing or newly generated summaries for older material when available and appropriate.
5. When active Tool results still create context pressure, summarize eligible completed results using the same summary contract as historical Chat material; preserve original results and active Tool protocol structure.
6. Re-account and validate the fully formatted request after every change.
7. Fail preflight if the mandatory/current context still cannot fit.

The ordering can evolve, but any policy must be deterministic enough to test and explain.

## 7. Tool execution and same-turn continuation

Tool execution is a first-class context-management scenario.

A Tool call pauses the pending assistant turn while Toolbox executes it. When execution completes, Worker resumes that same pending turn with the Tool result. The resume may be a new backend inference submission, but it is not a new user message or a new logical assistant turn.

For every resume:

- Reconstruct the required conversation and active-turn context.
- Include assistant Tool-call messages and corresponding Tool results accumulated so far.
- Include any required Tool protocol metadata and enabled Tool definitions.
- Recalculate the complete formatted request and generation reserve.
- Compact only eligible completed history outside the active exchange.
- Preserve call/result pairing, identifiers, status, protocol structure, and ordering. The model-facing content of an eligible completed Tool result may use a validated summary under the shared summary contract; the original full result remains preserved.
- Re-summarize from the preserved original result when a later stage needs detail not present in the current summary, using the same bounded summary mechanism rather than a separate retrieval Tool.
- Validate before backend submission.

This must support any number of Tool-call/pause/result/resume cycles. Do not special-case the second Tool call or assume the request size from the previous inference remains valid.

Pending calls, approvals, results, and continuation state must remain recoverable in the canonical conversation/execution state. A summary must never replace active protocol messages required to resume correctly.

## 8. Model and modality compatibility

Context capacity and accounting are model/runtime-specific.

The system must obtain the effective context window from the selected model/worker's actual runtime configuration, not from a global default or an assumed model-family value.

Token accounting must use the tokenizer and chat-template path compatible with the actual inference request. The final validation must account for the fully formatted request, not merely a pre-template message list.

Multimodal requests require separate attention. Image, audio, video, and other non-text inputs may consume context in ways that cannot be inferred from visible text length. The implementation must follow the actual backend's accounting/reporting capabilities and must not claim exact token counts when only estimates are available.

If the backend cannot expose an exact count before submission, the design must document the accounting guarantee, safety margin, and remaining uncertainty. A heuristic character/word estimate must not be described as exact model token accounting.

## 9. Summary lifecycle, provenance, and correction

Summaries and other derived context artifacts need a defined lifecycle.

At minimum, the design should account for:

- Which source messages or ranges a summary represents.
- When and by which mechanism it was produced.
- Whether it is current, stale, superseded, or invalidated by later corrections.
- How later messages update or extend it.
- How a user correction can supersede an incorrect summary.
- How summaries are regenerated from canonical history.
- Whether summaries are stored persistently or generated on demand.
- How concurrent conversation updates avoid producing stale summary state.

The canonical history remains the source of truth. Summaries are an optimization for preserving useful older context within a limited inference budget, not a prerequisite for inference.

The initial lifecycle is demand-driven and tied to inference preparation:
- Do not generate a summary merely because a Chat has accumulated messages.
- When context pressure requires older history to be represented more compactly, Context Management may generate or update a summary of eligible older complete turns before submitting the current inference.
- Keep the current user turn and active Tool protocol structure intact. Active Tool-result content may be represented by a validated summary under the shared summary contract when context pressure requires it; the complete original result remains preserved and can be used as the source for a later bounded re-summary. Keep the selected recent completed-history verbatim window according to the retention policy.
- Only finalized, persisted assistant turns become eligible for durable summary coverage.
- During Tool continuation, the canonical source snapshot remains pinned. Tool calls/results are transient active-turn additions, not new canonical history. The final assistant outcome is the expected new canonical addition and is picked up by the next inference preparation for possible summary extension.
- Backup/restore invalidates the existing summary after its database transition commits; replacement generation waits until the next inference preparation and occurs only if needed.

If summary generation fails, is unavailable, or cannot be completed within its bounded process, inference preparation must fall back to request-only history compaction. Context Management removes older eligible complete turns from the inference representation, starting with the oldest, then reprocesses and revalidates the candidate. Mandatory instructions, the current user turn, and active Tool exchanges remain intact. Canonical database messages and Tool results are never deleted or modified by this fallback. If mandatory material still cannot fit, fail before inference submission with a clear error.

Summary generation is strictly pre-inference and demand-driven. It occurs only while preparing an inference request and only when context pressure requires older eligible history to be represented more compactly. Context Management must not generate or update a summary after inference completion merely in anticipation of a future user message. If the Chat receives no further user message, no post-inference summary work is performed.

During preparation of an initial stage or Tool-resumed stage, Context Management may generate or update a summary using the currently selected Worker model when required to make that stage fit. The active-turn additions remain intact. A summary generated or updated during a Tool-resumed stage is still preparation for that stage, not background maintenance. If the inference turn completes, summary work stops; the final assistant outcome becomes canonical history and can be considered during preparation of a later user-triggered inference.

Summary generation itself must have a bounded input/output budget and must not recursively trigger unbounded summarisation. A separate summarisation model or service is deferred.

For the initial implementation, prefer rebuilding a summary from its covered canonical history rather than repeatedly summarizing an already-compressed summary. This avoids compounding information loss and gives rebuilds a straightforward correctness path. Incremental extension may be considered later as an optimization, with explicit safeguards and source-coverage validation.

The summary producer is the currently selected Worker model. A separate summarisation model or service is deferred. Summary generation itself must have a bounded input/output budget and must not recursively trigger unbounded summarisation.

## 10. Failure and observability

If summary generation fails, Context Management must fall back to request-only compaction of older eligible complete Chat turns. This changes only the inference representation; canonical database history remains untouched. It must then reprocess and revalidate the candidate.

If mandatory content cannot fit after this safe compaction, Context Management must stop before calling the model backend and return a clear application-level error.

It must not rely on a backend HTTP 400 as normal overflow handling, silently drop essential context, or report a successful inference preparation when accounting is uncertain beyond the documented policy.

Diagnostics should make it possible to understand:

- Which model/runtime context capacity was used.
- Generation reserve and safety margin.
- Input accounting before and after compaction.
- Which turns or material were compacted or represented by summaries.
- Whether Tool definitions/results contributed materially to the budget.
- Why preflight failed, if it failed.

Diagnostics should avoid leaking secrets or unnecessarily duplicating sensitive conversation content. Prefer message identifiers, ranges, categories, and token/accounting metadata over full prompt logging.

## 11. Persistence and recovery

The conversation database remains the owner of canonical messages and active-turn persistence. Context Management may eventually own derived summary records or metadata, but those records must be rebuildable from canonical history.

The proposed direction is to store durable conversation summaries/context state in a **separate database table**, rather than adding summary content to canonical conversation messages or Tool-call/result events. This keeps derived context maintenance independent from the actual chat history and protects the integrity of the event/message record.

A conceptual record is a mapping from a conversation to its derived summary context. The exact schema is deliberately not settled yet. At minimum, the design will need to identify the conversation and the portion of canonical history represented by the summary (for example, a source message/event watermark or covered-through identifier), so reconstruction cannot accidentally skip or duplicate messages. It may also need summary version/status and timestamps. Do not bind durable state to a transient Worker process ID; Worker restart or sleep/wake must not lose it.

The conversation association is the isolation boundary: every chat gets its own derived context record(s), even when several chats are handled by the same Worker. Whether summary content itself should be shared across model identities, or whether model-specific variants are needed, remains an open design decision. Keep that separate from the per-model runtime budgeting and formatting performed by the Worker-owned Context Management subsystem.

This storage is derived state, not a second canonical history. It must be possible to invalidate or rebuild it from the original conversation history. The first budgeting implementation may still use request-only compaction without writing summaries; persistent summary storage should be introduced only after its schema, source watermark, invalidation, concurrency, and recovery semantics are specified.

The design must define how summary writes interact with:

- Conversation edits and message deletion.
- Retry and regeneration.
- Interrupted or failed assistant turns.
- Tool execution recovery.
- Concurrent requests or conversation updates.
- Database migration and application restart.

A failed summary update must not corrupt canonical history or prevent a conversation from being reconstructed. Request-only compaction should not require a database mutation.

## 12. Proposed implementation progression

The detailed execution checkpoints and acceptance tests live in [CONTEXT_BUDGETING_TEMP.md](CONTEXT_BUDGETING_TEMP.md). The architecture suggests this progression:

1. **Inspect current behavior:** trace all model submission paths, request assembly, tokenizer/template use, context-size resolution, generation reserve, and Tool continuation state.
2. **Establish shared accounting:** implement or consolidate one preflight path for initial inference, continuation, retry, edit, and regeneration.
3. **Implement safe request-only compaction:** retain canonical history and compact oldest eligible complete turns from the inference representation.
4. **Protect Tool continuation:** verify every pause/resume cycle, call/result pairing, and repeated Tool round.
5. **Add summary capabilities:** define summary schema, provenance, update/invalidation, and bounded summarization execution before implementing persistent or hierarchical summaries.
6. **Add selective context retrieval:** only after relevance, provenance, privacy, and deterministic budgeting are designed.
7. **Verify runtime behavior:** test long ordinary conversations and multi-round Tool workflows under deliberately constrained context windows.

The first accepted implementation does not need every advanced strategy. It must establish the correct subsystem boundary and safe shared budgeting foundation so additional strategies can be added without redesigning inference ownership.

## 13. Non-goals and deferred decisions

The following are not prerequisites for the first budgeting slice:

- Vector databases, embeddings, or semantic search.
- Automatic retrieval or injection from the Library.
- A general-purpose long-term user Memory system. Conversation summaries and user memory are distinct concepts and need separate semantics.
- Arbitrary Tool-result truncation.
- Automatic changes to model context size or VRAM admission policy.
- Moving Scheduler, Manager, Worker, or Toolbox responsibilities into Context Management.

Open decisions to settle during design/implementation investigation include:

- The exact module/API boundary and prepared-request data contract.
- Whether token accounting can be exact for every currently supported text and multimodal request path.
- Generation reserve and safety-margin configuration semantics.
- Summary storage format and update/invalidation policy.
- Whether summaries are produced by the active model or another configured mechanism, and how their own inference is budgeted.
- How full Tool results can be referenced or selectively recovered after compaction.
- How context selection should evolve from deterministic recency-based policy to relevance-based retrieval.

## 14. Architectural invariants

1. Canonical conversation history is not destructively compacted to satisfy a model context limit.
2. Every model inference submission receives a fresh context preflight.
3. Accounting applies to the fully formatted, model-compatible request.
4. Generation capacity is reserved before allocating input context.
5. The current request, required instructions, and active assistant/Tool exchange are protected.
6. Tool-call/result protocol structure remains coherent.
7. Each Tool continuation is re-budgeted; no fixed number of Tool rounds is assumed.
8. Compaction and summaries are derived representations with provenance, not replacements for the source history.
9. Mandatory content that cannot fit causes a preflight failure before backend submission.
10. Context Management does not alter Manager/Scheduler/Worker/Toolbox ownership boundaries.
11. Advanced strategies are introduced incrementally and must not weaken the safe baseline.

## 15. Chat history is the primary context source

The Chat is the primary flow of canonical messages. Context Management is conversation-scoped and maintains derived context for that chat's active history. It should not treat each inference request as an unrelated message collection or make arbitrary request-local selections the normal definition of chat context.

The authoritative source is the chat's active canonical message flow, reconstructed using the database's existing turn eligibility rules. The current user turn and active native Tool continuation are included according to their lifecycle; only complete eligible historical turns can be represented by a durable summary.

A conversation ID identifies the chat, but not an immutable version of its history. In-place edits, backup/restore transitions, branch creation, attachment/document changes, and startup reconciliation can change what the active chat contains. Derived context therefore needs explicit source coverage and lifecycle notifications.

### 15.1 Ordered source coverage

Every persisted summary or other derived conversation artifact must carry a source manifest identifying exactly which canonical chat history it represents.

The manifest should identify:
- The owning existing conversation ID.
- The ordered existing message IDs represented by the artifact.
- A stable content/revision fingerprint for each represented message, not just its ID.
- The active/eligible state and turn outcome at coverage time.
- The source-selection/eligibility rules version used to determine which turns could be represented.
- The identity and content revision of referenced attachments or materialized documents that contributed to the derived artifact.
- The persisted structured Tool protocol attached to assistant messages, included in the message fingerprint or represented by an equally strong revision fingerprint.

Use existing conversation and message identities. Do not create parallel chat/message IDs or infer coverage from a highest-ID watermark. The physical manifest storage format remains a schema detail.

Current request-level system/developer instructions, Tool definitions, generation options, and transient active-turn continuation state remain separate request inputs. They are not absorbed into the durable chat summary.

### 15.2 Coverage follows complete eligible turns

The normal coverage unit is a complete eligible logical chat turn, not an arbitrary message boundary. The first deterministic strategy should cover a contiguous older run of complete eligible turns in the active chat history. Recent turns remain verbatim in the working prompt.

A covered turn may include:
- its user message;
- its completed assistant outcome;
- the persisted ordered assistant Tool-call/Tool-result protocol associated with that outcome;
- attachment/document content that materially contributed to the representation.

Do not summarize a pending, incomplete, interrupted, or otherwise ineligible turn. Active assistant Tool exchanges and unresolved approvals remain transient mandatory context and are never replaced by a historical summary.

Operational Tool-event rows are not a substitute for the persisted assistant Tool-call/result protocol that inference actually replays.

### 15.3 Normal inference uses the active chat timeline

Immediately before native Worker dispatch, the API performs the authoritative execution-time refresh of the active chat history. Context Management uses that refreshed chat snapshot and its existing eligibility rules as the source for preparation.

A stored summary is reusable only when:
1. Every source message it represents belongs to the current active chat history.
2. The covered turns remain the same ordered contiguous segment of eligible history.
3. Each source message still has the same content/revision fingerprint.
4. Its active state and turn outcome still agree with the manifest.
5. Every attachment/document dependency represented in the summary still resolves to the same content revision.

New completed turns appended after the covered segment do not by themselves invalidate the summary; they are simply newer uncovered history and can remain verbatim until context pressure requires a summary update. In a normal logical assistant turn, the pinned canonical snapshot is reused across Tool-resume stages. Tool calls/results are transient active-turn additions, and the only expected canonical addition after completion is the final assistant outcome. The next inference preparation can then extend or rebuild summary coverage if needed.

If any covered source changes or cannot be verified, the summary is stale and must be rebuilt from canonical chat history before it is used. When in doubt, canonical history wins.

### 15.4 Branch and backup are different chat-history transitions

Branching and backup/restore operations occur after the active inference has completed. They therefore do not need to interrupt or mutate a live native stage-preparation exchange. They must nevertheless notify Context Management as part of the chat lifecycle, and they must not be treated as equivalent operations.

**Branch creation: a new Chat with a copied history and a changed latest message**

A branch creates a new conversation with its own conversation ID and newly copied message IDs. It carries forward the eligible history, while the edited target/latest user message is represented by the branch's edited version. The parent Chat and its active history remain unchanged.

If the parent has derived context, Context Management should be invoked for the new branch. It may safely derive a new artifact from the parent's context only if it can account for the changed latest message and prove that the copied source coverage maps correctly; otherwise it rebuilds from the branch's actual canonical history. Parent coverage must never simply be assigned to the branch: the branch has new message identities, its edited message differs, and attachment references may have been cloned/remapped.

The parent Chat's derived context remains valid because branch creation does not mutate the parent timeline.

**Backup/preserve-continuation and restore: the same Chat's active timeline changes**

Backup is more delicate because it changes which messages constitute the active flow of the existing Chat. In the preserve-continuation path, the previous active continuation is moved into backup state and a replacement continuation becomes active. Restoring the backup performs the inverse kind of transition: the replacement active continuation is removed and the backed-up messages/Tool events become active again.

These are not merely edits to the latest message. Depending on the restore point, the active Chat can switch back to a substantially different conversation flow, including a different set and ordering of messages and Tool exchanges.

For both operations:
1. Commit the database transition first. The database's resulting active message timeline is authoritative.
2. Notify Context Management for the existing conversation ID after the transition.
3. Invalidate/clear the existing derived summary so it cannot be reused against the changed active timeline.
4. Do not synchronously generate a replacement summary as part of the backup/restore operation. The next inference prepares from the resulting canonical history and generates a summary only if context pressure requires one.
5. Never reactivate an older derived summary solely because its message IDs appear again after restore. Its previous coverage must not be assumed valid for the restored active timeline.

Backup/restore is an explicit summary-invalidation boundary. The first subsequent inference is responsible for deciding whether a new summary is needed.

If no derived context exists, there is nothing to invalidate or rebuild; the next normal context preparation can initialize it.

These lifecycle notifications do not require branch/backup UI operations to synchronously wait for a model-generated summary. The exact scheduling and failure UX remain to be designed.

### 15.5 Other source changes and validity

The manifest comparison and lifecycle handling must also detect:
- In-place message edits even when the database message ID remains unchanged.
- Changes to assistant outcome/status or persisted Tool protocol.
- A turn becoming eligible or ineligible under the authoritative selection rules.
- Attachment identity/content changes, missing attachment data, or changed materialized document content.
- Startup reconciliation changing pending turns or Tool operations into interrupted outcomes.

A message edit or eligibility change affecting covered material makes the artifact stale even if its message ID and position remain unchanged. When coverage cannot be proven, treat the artifact as stale and fall back to canonical history.

### 15.6 Concurrency and update rule

A summary update is tied to the exact active chat source manifest from which it was generated. Before publishing, verify that the active source manifest still matches. If source content or eligibility changed during generation, do not publish the result as current; rebuild from a fresh snapshot.

The first implementation should favor deterministic invalidation over incremental cleverness. A full rebuild from canonical chat history is acceptable when a covered source changes. Incremental extension is safe only when the prior manifest still matches and new complete turns are a valid continuation of the covered active history.

### 15.7 Storage and identity

Derived context remains conversation-scoped and survives Worker sleep, wake, and recreation. It is not keyed to a transient Worker process or a single model. The manifest reuses existing conversation and message IDs.

This section defines the chat-history lifecycle and validity contract, not the final SQL schema, fingerprint algorithm, summary format, or rebuild scheduling policy.

## 16. Per-stage preparation and native validation contract

Option B separates context preparation from authoritative prompt validation. The contract must preserve that separation for the initial inference and every native Tool-resumed stage.

### 16.1 Inputs belong to distinct categories

A preparation operation needs a coherent snapshot of the following inputs. They should remain distinguishable in the contract rather than being flattened into an undifferentiated message list.

**A. Canonical source snapshot**
- Existing conversation ID.
- Ordered active-chat canonical message IDs.
- The authoritative active-chat message content and structured Tool protocol.
- Source fingerprints and attachment/document dependency identities needed to validate derived-context coverage.
- The active-chat turn eligibility established by the execution-time database refresh.

This snapshot is the basis for durable summary coverage. It is not replaced by the native Worker’s mutable stage message array.

**B. Current stage state**
- The complete structured message array that the native dispatcher is about to submit.
- Enough provenance to distinguish canonical history messages from request instructions and transient active-turn messages added during Tool continuation.
- The logical turn identity and current stage correlation identity.

The stage state is authoritative for the immediate next inference. After each Tool batch, it includes the complete ordered assistant Tool-call/result exchange accumulated so far. Context Management must preserve that active exchange while preparing the historical portion.

**C. Current request configuration**
- System/developer instructions.
- Current Tool definitions and protocol configuration.
- Generation options, including the requested output limit.
- Any request-specific formatting options.

These are reapplied to every native stage. They are not absorbed into the durable conversation summary.

**D. Native runtime and validation data**
- Registered runtime model key and relevant loaded-model identity/provenance where available.
- Effective per-slot context capacity.
- Parsed requested output limit.
- Actual processed prompt accounting from the native route, with the metric explicitly identified (for example, server token-list count and, where available, separate multimodal position information).
- Modality/processing information needed to explain accounting guarantees.

The native route is authoritative for these runtime values. Context Management must not infer them from a global default, model-family assumptions, or visible message text.

### 16.2 Preparation and validation are separate operations

The logical lifecycle is:

1. API execution-time refresh establishes the authoritative active-chat source snapshot.
2. Scheduler selects the Worker and performs its normal wake/awake transition before dispatching the model turn. Context Management runs only after the selected Worker's model is awake; it never initiates a separate model load/wake or uses another model.
3. Manager passes the existing conversation identity and active-chat source snapshot/coverage metadata with the initial native model-turn request.
4. Before each inference stage, the native dispatcher requests a prepared structured message representation from Worker-owned Context Management.
5. Context Management validates any reusable derived context against the canonical source snapshot and prepares the current stage while preserving mandatory instructions and active-turn protocol. Any required summary inference uses this same already-awake Worker model.
6. The native route applies the active chat template and processes text or multimodal inputs.
7. Before task submission, the native path measures the processed prompt and obtains effective slot capacity and parsed output limit.
8. The native path returns its measured prompt/runtime facts to Context Management. Context Management applies the agreed usable-budget and generation-headroom policy and replies with accept, revise, or fail.
9. The native path independently enforces its hard runtime prompt limit. Only a candidate accepted by policy and within the hard limit is submitted to slot scheduling.

Steps 3–8 repeat for the initial stage and every Tool-result resume. A successful previous stage does not imply that the next stage fits.

### 16.3 Validation feedback and rebuild

Context Management cannot know the exact final prompt cost from structured messages alone. The native validation gate must therefore be able to return the actual processed-prompt metrics to the app.

If the candidate exceeds the agreed usable budget, the contract needs a feedback path for Context Management to provide a revised structured representation. The native route must then reapply the template and rebuild token/MTMD processing before validating again. It must not reuse tokenized prompt state or media-buffer associations from a structurally changed candidate.

The exact feedback protocol remains open, including:
- whether the native gate returns only metrics/status or also categorized accounting details;
- how Context Management chooses the next safe compaction step from those metrics;
- whether a revised candidate is requested one step at a time or supplied as an ordered set of alternatives;
- how many rebuild attempts are permitted and how that bound is enforced;
- how an unfit mandatory context is reported without submitting a task.

The responsibilities must remain distinct: llama.cpp reports authoritative processing/capacity facts and enforces its hard prompt limit; betterVRAMd Context Management applies the usable-budget/headroom policy and chooses whether to accept, revise, or fail the candidate. The native route must not queue a candidate that violates its hard limit, and the app must not claim that a candidate is policy-safe without using the native measurements. Neither side may silently weaken the other's responsibility.

### 16.3.1 Tool-result pressure policy

When a Tool batch has completed and the next native stage is being prepared:

1. Preserve the active-turn Tool-call/result exchange intact and in its original order. Do not truncate, partially remove, or rewrite structured Tool protocol as ordinary history compaction.
2. If the candidate exceeds the usable context budget, compact older eligible canonical Chat history first. The current user turn and active-turn additions remain verbatim.
3. Rebuild the structured request and have llama.cpp reapply the template and repeat text/MTMD processing and measurement. Never reuse processed prompt state from a structurally changed candidate.
4. If mandatory current-turn content still cannot fit after eligible older history has been compacted, fail the stage clearly before inference submission. Do not silently truncate the Tool result or weaken the hard runtime limit.

This is the initial policy. Tool-result summarization is a separate future capability and is not part of ordinary conversation-history summarization. It would require an explicit contract for preserving the meaning and provenance of Tool output and is not authorized by this policy.

### 16.4 Stage provenance and correlation

The native exchange needs to distinguish:
- the originating IPC request,
- the logical assistant turn,
- the individual inference stage within that turn.

The existing request ID and turn ID should be reused. A stage correlation value is additionally required so delayed or duplicate preparation/validation replies cannot be applied to another stage. This is ephemeral protocol correlation, not a replacement conversation or message identity.

The stage message representation needs explicit provenance for each message. Role and content shape are insufficient: a persisted Tool message and a Tool message produced during the current native turn can look identical while having different lifecycle requirements.

The canonical active-chat source snapshot is pinned for the lifetime of the logical assistant turn. It is established by the authoritative API refresh immediately before Manager dispatch and is not silently refreshed or replaced between native stages. Each Tool-resume stage uses that same canonical snapshot plus the active-turn additions accumulated so far. A later user message queued in the same Chat must not enter an already-running logical turn midway through its Tool cycle. Chat changes committed after the snapshot are picked up by the next turn's authoritative refresh.

The logical provenance categories are:

1. **Canonical active-chat history:** persisted messages reconstructed from the authoritative active Chat timeline, including the current persisted user message. Only older, complete eligible turns may be represented by durable summary context. The current user turn remains verbatim and is not summary-eligible until its assistant outcome is finalized and persisted.
2. **Request instructions:** system/developer messages supplied for the current inference request. They must be preserved and reapplied at every stage, but are not part of the durable Chat summary.
3. **Active-turn additions:** assistant Tool-call messages, completed Tool results, and any other transient protocol material accumulated inside the native logical turn but not yet finalized into canonical persisted history. These must remain ordered and coherent across every stage and must not be compacted as ordinary old history.

Tool definitions, generation options, and formatting configuration remain separate request configuration; they are not message provenance categories and must not be absorbed into the durable summary.

When the logical assistant turn is finalized, its completed Tool protocol is persisted with the assistant outcome. On a later inference, that protocol is reconstructed as canonical active-chat history rather than treated as transient active-turn state. Pending approval calls are not completed Tool exchanges and must remain outside the completed protocol until their outcomes are resolved.

### 16.5 Media and request lifetime

The native route remains responsible for resolving and processing multimodal payloads. Raw media buffers remain native request-local state and are not moved into durable Context Management storage.

If validation requests a changed structured message representation, native code must rebuild the route's parsed request and media processing from the revised representation. It must preserve correct message-to-media association and must not reuse a flat media-buffer list after messages or media parts have been removed or reordered.

The Python Context Management contract should exchange structured message data and source/provenance metadata, not native server token objects, raw media buffers, slot IDs, or KV-cache state.

### 16.6 Failure and cancellation behavior

The contract must define terminal outcomes for:
- preparation success,
- candidate accepted by native validation,
- candidate requires safe compaction/rebuild,
- mandatory context cannot fit,
- preparation or validation failure,
- stale/unknown/duplicate stage response,
- request cancellation,
- Worker shutdown.

A native stage waiting for Context Management must wake on cancellation or shutdown. The IPC reader callback remains transport-only; context work and any reply request that waits for an acknowledgement must run on a separate consumer/executor. Preparation and validation events are internal Worker protocol traffic, not user-visible chat stream events.

A failed preparation must stop before inference submission and produce a request-level error with enough diagnostics to identify the stage and accounting failure. It must not leave the logical turn waiting indefinitely or corrupt the active Tool-call/result exchange.

All preparation retries, progressive compaction attempts, and same-Worker summary inference belong to the lifetime of the already-awake Worker request. Context Management must not independently sleep or wake the model. On terminal preparation failure, request cleanup must release every in-flight/awake reference and pending native stage resource. Control then returns to the Scheduler's normal queue-aware lifecycle policy; when no further work is queued for that Worker, it must be allowed to sleep rather than being kept awake by the failed preparation.

### 16.7 Contract boundary, not final wire schema

This section defines the responsibilities and information that must cross the boundary. It does not finalize IPC command names, JSON field names, exact stage-state serialization, retry protocol, SQL schema, or compaction policy.

The first implementation slice should turn this logical contract into explicit Python and C++ types and state transitions only after the remaining feedback/rebuild questions are resolved. It must preserve the native Tool loop and the existing Manager/Scheduler/Worker/Toolbox ownership boundaries.

## 17. Validation feedback protocol options

The source investigation establishes that the native route can pause after template application and prompt processing, before task submission, while the route-local request and media state remain alive. The main IPC reader can receive a correlated reply while the model-turn dispatcher waits. This makes an app decision at the post-processing gate feasible.

The remaining design question is how often that gate must synchronously involve betterVRAMd.

### 17.1 Option A: explicit app decision for every processed candidate

For each candidate:
1. Native code applies the template and processes text/MTMD input.
2. Before task submission, native code sends a correlated measurement event containing the actual prompt metrics, effective capacity, and parsed generation limit.
3. The app's internal context consumer invokes Context Management.
4. Context Management returns one of: accept this candidate, provide a revised structured message representation, or fail with a reason.
5. Native code queues the already-processed task on accept, rebuilds the request on revise, or returns an error on fail.

**Advantages**
- The app directly applies its own usable-budget and generation-headroom policy using actual native measurements.
- The native route can reuse the already-tokenized task on acceptance.
- Compaction can be iterative and informed by the measured result of each candidate.
- The ownership contract is explicit and easy to reason about.

**Costs**
- Adds a blocking app roundtrip for every inference stage, including candidates that fit comfortably.
- Each additional compaction attempt adds another measurement/decision cycle.
- Requires a dedicated internal event/response path and well-defined wait/cancellation handling.

### 17.2 Option B: app supplies an ordered candidate set

Context Management prepares multiple progressively compacted candidate message representations in one response. Native code processes them in order and selects the first candidate that satisfies the app-supplied budget target and the hard runtime limit.

**Advantages**
- Avoids an app roundtrip after every candidate.
- Keeps all template/tokenization/MTMD measurements native.
- Allows the native route to reuse the selected candidate's already-processed task.

**Costs**
- The app must generate a useful candidate sequence without seeing the exact cost of each candidate first.
- Candidate payloads and repeated media processing may increase memory and work.
- The protocol needs deterministic ordering, candidate identity, and a clear all-candidates-failed result.
- It is less adaptive when a candidate is close to the limit or when multimodal processing changes the expected cost.

### 17.3 Option C: native fast-path check with app callback only when needed

The app supplies explicit policy inputs with the prepared request (for example, the configured generation reserve and safety margin). Native code measures the processed prompt and compares it with the resulting app-defined target. If it fits, it queues without waiting for another app decision. If it does not, it sends the measurement to Context Management and waits for a revised candidate or failure.

**Advantages**
- Avoids the post-processing roundtrip for the common fit case.
- Keeps the policy parameters owned/configured by the app while using native measurements.
- Retains adaptive compaction for candidates that exceed the target.

**Costs**
- The native side must evaluate a small, precisely specified policy expression supplied by the app.
- The contract must distinguish applying app-supplied numeric policy inputs from owning the policy itself.
- More protocol states exist than in Option A, especially around fast-path acceptance and slow-path revision.

### 17.4 Protocol decision remains open

The options above are investigation branches, not an accepted protocol design. No option is selected yet.

The next architecture investigation should resume from the existing IPC source findings and trace the concrete protocol mechanisms available on both sides: command/event framing, request correlation, reply routing, concurrent pending operations, dispatch-thread waiting, cancellation and shutdown wake-up, error propagation, and the Python reader/consumer execution model. The goal is to select and specify the actual IPC exchange for per-stage context preparation and post-processing validation while preserving the existing native Tool-call/result flow.

This is a continuation of the P8.2 native Worker investigation, not a request to redesign the Worker architecture or reopen already-established ownership boundaries. The exact event and reply types, stage state machine, and native route integration should be documented from the source before implementation.

## 18. First persistence schema candidate

The current database is SQLite, with additive schema migrations controlled by ConversationDatabase.SCHEMA_VERSION. Canonical conversation rows and messages already have stable IDs, conversation deletion uses foreign-key cascades, and message content plus Tool protocol are stored separately from operational Tool events.

A deliberately small first persistence shape is:

**Table: conversation_contexts**

| Column | Purpose |
|---|---|
| conversation_id | Primary key and foreign key to conversations(id) with ON DELETE CASCADE; one current derived-context record per conversation |
| summary_json | Structured derived summary content; never canonical conversation content |
| source_manifest_json | Ordered source-coverage manifest using existing message IDs and content/dependency fingerprints |
| source_manifest_sha256 | Digest of the canonical serialized manifest for fast equality and compare-before-write checks |
| artifact_version | Monotonically increasing revision of the stored derived artifact |
| format_version | Version of the summary representation format |
| selection_policy_version | Version of the canonical turn-selection/eligibility rules used to establish coverage |
| producer_model_key | Registered model key/name used to generate the summary, when model-generated |
| producer_model_revision | Optional stronger model revision identity when available; the current registry does not guarantee one |
| created_at | Creation timestamp |
| updated_at | Last successful update timestamp |

The manifest should contain ordered complete-turn entries. Each entry reuses the existing user and assistant message IDs and includes their content/revision fingerprints, the assistant outcome and persisted Tool-protocol fingerprint, plus any attachment/document dependencies that materially contributed to the summary. Coverage remains a contiguous run of eligible turns from the active chat timeline for the first implementation.

The manifest can be stored as canonical JSON in this first version. A separate row per covered message is not required to establish validity and would introduce more migration and cascade behavior. If later query patterns or hierarchical summaries require normalized coverage rows, that can be a deliberate follow-up migration. The JSON manifest must still be validated against current canonical records; its digest is an integrity/equality aid, not proof by itself.

### 18.1 Why one row per conversation is a reasonable first step

- It matches the initial requirement for a separate chat-to-summary/context record.
- Conversation identity remains the isolation boundary and existing conversation ID is reused as the key.
- It survives Worker sleep, wake, and recreation without binding state to a Worker process or model instance.
- A single summary can represent cross-model conversation history; the producer model is provenance, not source ownership.
- Model-specific prompt formatting and budgeting remain runtime work performed for each selected Worker.
- Whole-conversation deletion naturally cascades the derived record.

This is a first-slice shape, not a commitment that the product will forever have only one summary per conversation. If multiple independent artifacts or hierarchical summaries become necessary, the storage can evolve to one-to-many artifact records with their own coverage manifests.

### 18.2 Staleness and concurrency

Do not rely on a stored stale boolean as the source of truth. Eligibility is determined by comparing the stored manifest with the authoritative active-chat source snapshot for the current request. A mismatch means the record is not reusable for that active chat history.

Summary generation occurs outside a long-running database write transaction. Before publishing:
1. Begin a write transaction.
2. Reconstruct or verify the source manifest against the current canonical database state.
3. Confirm that it matches the snapshot used to generate the summary.
4. Confirm that the expected artifact revision has not been superseded by another writer.
5. Update the derived record and increment its artifact version.
6. Commit atomically.

If source content or eligibility changed during generation, do not publish the result as current. Rebuild from a fresh snapshot. A failed or stale summary write must never block canonical conversation writes or corrupt conversation history.

The exact fingerprint serialization, hashing algorithm, and treatment of external Library document changes still need to be specified against the attachment/document materialization paths before schema implementation.

## 19. Source fingerprint contents

The coverage manifest needs fingerprints that detect changes relevant to the inference representation, including in-place edits that retain the same database message ID. The fingerprint should represent what an eligible active-chat turn contributes to future inference, not indiscriminately hash every database field.

### 19.1 Per-message context fingerprint

A candidate message fingerprint should be computed from a versioned canonical representation containing:

- Existing database message ID, role, client-message identity, and conversation position.
- The normalized message content that the authoritative context-selection path actually replays.
- The persisted structured Tool protocol for assistant messages, when present.
- The message's turn-pairing relationship and relevant outcome/eligibility classification.

The content projection must follow current replay semantics. For example, persisted assistant reasoning content is not currently replayed as ordinary context, so changing only that display/inspection field should not be treated as a change to the material represented by a summary. If replay semantics change in the future, the fingerprint/coverage version must change accordingly.

Do not use the operational Tool-events table as a substitute for the persisted assistant Tool-call/result protocol. The latter is part of the inference representation and must be fingerprinted.

### 19.2 External content dependencies

Message content may refer to material whose bytes or resolved text live outside the message row. Include the identity and content revision of every such dependency that materially contributed to the derived summary.

For managed image attachments, the dependency record should include the existing attachment ID and stored content digest, with the attachment store's integrity verification remaining authoritative. A missing attachment or digest mismatch makes the derived artifact ineligible.

For Library documents, use the digest of the materialized text/content snapshot actually supplied to inference, together with the source identity and extraction/materialization version needed to explain that representation. A mutable Library reference by itself is not a stable content fingerprint. If the current materialization cannot be reproduced or verified, do not assume the old summary remains valid.

Multimodal-derived information in a summary is therefore covered by the media/document content identity, not merely by the visible text of the user message.

### 19.3 Canonical serialization and digest

The manifest and per-message fingerprint inputs need a versioned canonical serialization before hashing. A candidate deterministic representation is UTF-8 JSON with stable object-key ordering, compact separators, finite JSON values only, and array order preserved. SHA-256 is consistent with the existing attachment integrity mechanism and is a suitable candidate digest.

Maintain both:
- a fingerprint for each covered message/turn and its content dependencies, so a mismatch can be diagnosed precisely;
- a digest for the complete ordered source manifest, so exact coverage equality can be checked efficiently.

The manifest version must identify the canonicalization/fingerprint rules. Changing those rules requires a version change and deliberate invalidation or migration; old digests must not be compared as though they were produced by the new algorithm.

These are fingerprint design recommendations, not finalized helper names or code. Exact normalization must be verified against the current database reconstruction path before implementation.


## 20. Native Context Management IPC contract (proposed v1)

This contract extends the existing framed main IPC channel. It does not add a socket, change Worker ownership, move the native Tool loop, or make Context Management responsible for model lifecycle. The selected Worker is already awake before the first Context Management event. Summary inference uses that same Worker model through an independent ordinary inference request.

### 20.1 Correlation identities

Every exchange is correlated by all of the following:

- `model_turn_request_id`: the original IPC request ID for the still-pending `model_turn`; this remains the cancellation identity.
- `turn_id`: the existing logical assistant-turn identity.
- `stage_id`: a distinct ephemeral ID for one inference stage, created by the native dispatcher. A stage is the initial inference or one Tool-result continuation.
- `stage_sequence`: monotonically increasing stage order within the logical turn.
- `candidate_revision`: monotonically increasing candidate revision within the stage, beginning at zero and increasing whenever Context Management returns revised structured messages.

The existing outer IPC request ID remains independent for every reply command. Replies must echo and match the originating model-turn request ID, turn ID, stage ID, stage sequence, and candidate revision. No conversation or message IDs are invented; existing conversation/message identities remain in the canonical source manifest and message provenance.

### 20.2 Events and reply commands

The native dispatcher emits two internal event types over the existing `turn_event` frame:

1. `context_prepare`: emitted before every initial or Tool-resumed inference stage is submitted to the chat route. It carries the stage correlation, conversation identity, the current structured candidate messages with explicit provenance, and the request-scoped context/session reference established for this logical turn.
2. `context_validate`: emitted after the native route has applied the template and processed text/MTMD input, but before task submission. It carries the same stage/candidate correlation plus authoritative native prompt and capacity measurements.

Python handles these events on the existing IPC reader only long enough to validate and enqueue them. A separate Context Management consumer/executor performs the work and sends one of two ordinary IPC reply commands:

- `context_prepared`: response to `context_prepare`. It returns either a prepared structured message candidate (with provenance retained) or a terminal preparation failure.
- `context_decision`: response to `context_validate`. It returns exactly one decision: `accept`, `revise`, or `fail`. A `revise` includes the replacement structured messages and advances candidate revision. An `accept` authorizes submission of the already processed candidate. A `fail` terminates the stage before inference submission.

Both reply commands use their own outer IPC request IDs and carry the full correlation tuple. The native side validates the reply against a pending Context Management operation keyed by turn and stage. Context Management pending state is separate from the Tool-call/result map.

The Python IPC client must preserve the existing public `on_turn_event(data)` callback contract. Add a separate internal Context callback, conceptually `on_context_event(model_turn_request_id, event_data)`, for only `context_prepare` and `context_validate`. The outer frame ID supplies the original model-turn request ID. Context events are validated and enqueued by the IPC reader, then handled by the Worker-owned Context Management executor; they never enter Manager's public turn-event relay or the API SSE/Tool-call consumer. The callback must not perform blocking Context work or wait for an IPC reply.

The reply payloads use the common fields `model_turn_request_id`, `turn_id`, `stage_id`, `stage_sequence`, and `candidate_revision`. `context_prepared` adds `outcome: "ready" | "fail"`; ready carries `messages` and `provenance`, fail carries a typed `error: {code, message}`. `context_decision` adds `decision: "accept" | "revise" | "fail"`; revise carries replacement `messages` and `provenance`, fail carries the same typed error. For revise, the echoed revision identifies the rejected candidate; native code advances exactly one revision. Each command's outer IPC request ID correlates only its own acknowledgement and is not the model-turn cancellation identity.

The current Worker protocol does not yet implement these Context events or reply commands. The updated `docs/worker-ipc.md` marks them as planned rather than current behavior.

### 20.3 Stage state machine

A stage follows this sequence:

1. Native dispatcher creates the stage ID and emits `context_prepare`.
2. Context Management validates/reuses derived summary state and applies progressive oldest-first compaction only if the current request requires it. Any summary inference uses the already-awake selected Worker model.
3. Native dispatcher receives `context_prepared` and invokes the native chat route with the returned structured messages.
4. The route renders the template and processes text or multimodal content, then emits `context_validate` before `rd.post_tasks()`.
5. Context Management evaluates actual native measurements against the usable context budget and generation headroom.
6. On `accept`, native code submits the already processed task. On `revise`, native code rebuilds the chat request from the returned structured messages, reapplies the template, reprocesses media/tokenization and emits another validation event with the next candidate revision. On `fail`, native code terminates the stage without submitting inference.
7. Once an accepted inference completes, the native dispatcher continues its existing response/Tool-call logic. A Tool-result continuation creates a new stage ID and repeats the same preparation/validation lifecycle against the pinned canonical snapshot plus ordered active-turn additions.

A revision never mutates the already processed task in place. The complete route parse/render/media/tokenization path runs again. Candidate revision must strictly advance and must not accept a stale or duplicate reply.

### 20.4 Event and payload responsibilities

The prepare event must carry enough information for Context Management to distinguish:
- canonical active-chat history and the pinned source snapshot;
- request system/developer instructions;
- active-turn additions, including complete ordered Tool-call/result exchanges;
- request configuration such as Tools, formatting and generation options.

The current native model-turn payload does not yet carry conversation identity or canonical message IDs. The protocol implementation must extend that initial payload to include the existing `conversation_id` and the execution-time-refreshed canonical source snapshot/coverage manifest (including its ordered existing message IDs and fingerprints). This is required input, not optional diagnostic metadata. The native dispatcher retains this pinned source identity for the lifetime of the logical turn and includes/references it in every `context_prepare` event. The Python Worker Context Management session is keyed by the existing `turn_id` and references the existing conversation ID; it must not invent a parallel conversation/message identity.

The source handoff belongs at the existing API `_prepare_queued_conversation_context()` execution-time refresh. That function reloads the active conversation, selects eligible DB rows, resolves image/document content, restores persisted assistant Tool protocol and appends the transient Tool-protocol tail. The selected DB rows retain both canonical database `id` and client `client_message_id`; the latter is currently used for selection but is not a substitute for the canonical DB ID in the coverage manifest.

The API should preserve a separate request-scoped source snapshot beside `request.structured_messages`, then Manager forwards `conversation_id` and `source_manifest` separately in the native `model_turn` payload. Do not try to reconstruct source identity from the final structured prompt: the current refresh strips row identity when it creates the role/content message array. The canonical fingerprint must be based on stored source content and persisted Tool protocol, with attachment/document dependency revisions represented separately from their resolved inference payloads. Exact canonical serialization/hash and dependency fingerprint helpers remain for P8.3.3.

Later Tool-resumed stages carry the same source identity and updated active-turn additions. The final assistant outcome is not part of that snapshot; it becomes canonical only after the logical turn completes and is considered during a later user-triggered inference.

The validation event must report, at minimum:
- candidate revision and stage correlation;
- processed server token-list count;
- effective slot context capacity;
- parsed output-token limit/reserve;
- modality and whether the MTMD path was used;
- media/model-position accounting separately where the native path can provide it.

Server token-list count and multimodal model-position accounting must remain distinct metrics. Context Management applies the application usable-budget/headroom policy; native code remains authoritative for actual processing and hard runtime enforcement.

The prepared/decision replies must preserve structured message order and per-message provenance. A revised candidate may change canonical-history representation through compaction, but must retain the current user message, request instructions and active-turn additions intact. The active Tool-call/result exchange is never truncated or partially rewritten as ordinary history.

### 20.5 Same-Worker summary inference

Context Management runs only after Scheduler has awakened the selected Worker for the model turn. It does not issue load, wake, sleep, or model-selection commands.

If summary generation is required, the Context Management consumer submits a separate, bounded ordinary inference request to that same Worker/model. This request:
- uses the already-loaded model;
- does not use Tools;
- has its own bounded input and output budget;
- is submitted from the consumer/executor, never synchronously from the IPC reader callback;
- does not submit the waiting candidate inference task until preparation and validation accept it.

The native candidate route waits before task submission and does not reserve a llama slot at that point. Its request/awake reference is not a slot reservation. The summary request can therefore use normal Worker slot scheduling.

This also applies to the Tool-call gap with `parallel = 1`: the native route completes and releases the inference slot before the dispatcher waits for Tool results. Context Management can run summary inference sequentially during that wait, then the Tool-result continuation uses the same slot afterward. No second parallel slot is required. The one-slot setting limits simultaneous inference tasks, not sequential inference requests within one logical model turn.

This is source-based lifecycle reasoning from the custom llama.cpp fork. Runtime confirmation is still required that no additional route lock or resource prevents the independent request from progressing.

### 20.6 Pending operations, duplicate replies and ordering

Native code maintains Context Management pending state independently from pending Tool results. Each pending operation records the originating model-turn request ID, turn ID, stage ID, stage sequence, candidate revision and expected reply type.

Only one preparation/validation exchange for a given stage and candidate revision may be outstanding at a time. Replies are accepted only when all correlation fields and the expected state match. Unknown, duplicate, stale, out-of-order or wrong-type replies are rejected and cannot mutate another stage. A reply for an ended stage is rejected.

The Python consumer/executor owns accepted events after enqueueing. It must produce exactly one terminal reply for each accepted event, including a structured `fail` reply when preparation raises or cannot produce a candidate. The IPC reader callback must never block waiting for Context Management work or for the reply command's acknowledgement.

### 20.7 Cancellation, shutdown and failure cleanup

A pending native wait must wake on:
- its valid correlated reply;
- cancellation of the originating model-turn request;
- Worker/server shutdown;
- peer disconnect or IPC channel failure;
- explicit teardown of the logical turn.

Cancellation uses the original model-turn request ID, not the independent reply command ID. Shutdown and cancellation must notify all pending Context Management waiters and clear their state, following the existing Tool-result wait lifecycle.

No arbitrary timeout is introduced in this contract. The normal consumer path must guarantee a terminal reply. A consumer supervisor must detect a failed executor and fail its outstanding accepted events; if the Python process or IPC peer exits, socket/channel failure wakes the native side. A consumer that silently stops making progress while the process and channel remain healthy is an unresolved operational failure mode and must not be hidden by an invented timeout.

On terminal preparation failure, native code does not submit the candidate task. It returns a request-level error, clears pending stage state and releases route/request awake references. Scheduler then applies its normal queue-aware sleep policy; Context Management does not directly sleep or wake the model.

### 20.8 Protocol invariants and implementation boundary

- Existing `model_turn` and Tool-call/result flow remain intact.
- Existing main framed IPC channel is reused; cancellation channel remains dedicated to cancellation.
- Python IPC reader callbacks remain transport-only.
- Context Management work and summary inference run on a separate consumer/executor.
- Every inference stage, including Tool-result resumes, passes through preparation and native validation.
- Native code owns actual prompt processing and hard limits; the app owns compaction and usable-budget policy.
- Revised structured messages require complete route reprocessing.
- The selected Worker remains awake throughout the active request; terminal failure releases its awake/in-flight references for Scheduler lifecycle handling.
- Canonical history is pinned for the logical turn and is never mutated by compaction.

This is the proposed logical IPC contract for P8.3. The logical Python/C++ protocol types, correlation tuple, candidate revision rules and native stage state transitions are defined in `docs/CONTEXT_P8_3_1_IPC_PROTOCOL_TYPES_SLICE_TEMP.md`. Exact source mapping, JSON field names, route callback integration and error propagation remain for P8.3.2; those implementation details must preserve the semantics defined here.


## 21. P8.3.3 implementation-boundary decisions

The P8.3.3 review selected a request-scoped typed Context control object shared by the native logical-turn dispatcher and its private chat-route invocation.

The control result is one of:
- `proceed`: consume the normal successful route response;
- `revise`: route posted no task; dispatcher takes the replacement structured candidate, advances the candidate revision once, and reruns the complete route;
- `fail`: route posted no task; dispatcher returns a typed logical-turn failure.

The control object is optional and exists only for a managed native model-turn route invocation. Ordinary HTTP routes retain their existing handler and response behavior. The dispatcher checks the control outcome before interpreting a null response or HTTP status. Do not encode Context revision as an HTTP error. The validation gate remains after prompt/task processing and before `rd.post_tasks()`; rejected candidates cannot submit tasks.

The API's execution-time refresh should attach an opaque `context_source` snapshot to the claimed `InferenceRequest`. Scheduler preserves it without interpreting it. Manager forwards it and the existing `conversation_id` separately from model-visible messages, Tools and generation options. The manifest is sourced from canonical DB rows, using DB message `id` as canonical identity and retaining `client_message_id` only as secondary provenance.

The Context executor belongs to the host-side Python `WorkerProcess` that owns the backend. The IPC reader only dispatches Context events to a separate callback that receives the original native model-turn request ID and enqueues work. The existing public `on_turn_event(data)` callback remains unchanged. The Worker executor performs Context policy, persistence-adapter operations, same-Worker summary inference and correlated reply submission.

Worker construction currently receives configuration through LifecycleController's worker factory. The Context persistence adapter must therefore be explicitly injected through that construction path after the Manager's database initialization order is understood. It must expose derived Context storage operations only; canonical conversation history remains owned by ConversationDatabase.

Summary inference uses a Tool-free ordinary `chat_completion`, not `model_turn`. Only `model_turn` creates Context stage events, so the recursion boundary is structural and the private purpose marker is consumed in Python before native payload serialization.

The next implementation boundary is P8.4.1: implement and review the IPC Context event/reply transport independently, leaving the route gate and Context policy disconnected. This makes request correlation, acknowledgement, cancellation and shutdown behavior independently reviewable before native route interception is connected.


---

## Current implementation decision: history representation strategies

This section records the implemented per-message summary path and supersedes earlier proposed summarization/compaction flows wherever they conflict.

| Strategy | Name | Behavior | Status |
| --- | --- | --- | --- |
| 0 | \`history-trim-oldest-retry\` | Remove the oldest historical message from the inference representation, remeasure, and retry. | Active baseline and fallback. |
| 1 | \`per-message-summary\` | Generate and persist summaries for individual user/assistant messages; reuse valid summaries for historical context. | Implemented. |
| 2 | \`map-reduce\` | Split oversized source material into bounded chunks, summarize chunks, then combine their summaries. | Disabled in the production Worker path, retained in code. |
| 3 | \`per-message-summary-aggregation\` | Deterministically aggregate existing per-message summaries into one historical inference-context message. | Implemented behind an independent setting; requires Strategy 1. |

### Strategy 1: per-message summaries

The canonical conversation remains authoritative. Before inference, the Worker may summarize only the incoming current user message. After inference, it may summarize the final assistant response. Each derived summary is persisted separately and bound to its source-message fingerprint. Historical messages are never backfilled just because a later turn selects them.

When preparing a later inference context, valid saved summaries are available as derived representations. A missing or unusable summary does not block inference and does not cause a new historical summary-generation request. The latest user message always remains complete and separate.

### Strategy 3: deterministic aggregation

When enabled alongside Strategy 1, Context Management loads the available summaries for eligible historical user/assistant messages and combines them without invoking the model. It replaces the many historical message representations with one derived user-role context message. The canonical conversation and individual summary records remain unchanged.

The aggregate has three independently populated sections:

\`\`\`text
CONTEXT:
#1 ...
#2 No summary available.
#3 ...

RETAIN:
#1 ...

OPEN:
#3 ...
\`\`\`

- References are short, chronological, one-based positions among eligible historical messages, not database IDs.
- Every eligible historical message contributes one CONTEXT entry. A missing or unusable summary is represented there as \`No summary available.\`
- RETAIN and OPEN contain only actual details from summaries that provide those sections. They do not receive missing-summary placeholders.
- Entries are not deduplicated across source messages, rewritten, or merged by another model call.
- The latest user message and required instructions remain separate from the aggregate.
- The aggregate is derived for inference only. It is not persisted as a replacement summary and never replaces canonical history.

If the complete aggregated candidate still exceeds the usable context budget, Strategy 0 removes exactly the oldest represented historical message from the aggregate, rebuilds the aggregate deterministically, and asks the native path to measure again. This repeats until the candidate fits or no eligible historical entries remain. The latest user message is never trimmed.

The independent settings are \`context.message_summaries_enabled\` (Strategy 1) and \`context.message_summary_aggregation_enabled\` (Strategy 3). Strategy 3 cannot be enabled without Strategy 1.
