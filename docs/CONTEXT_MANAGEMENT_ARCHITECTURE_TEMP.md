# Context Management Architecture (TEMP)

**Status:** TEMP architecture under implementation reconciliation. Sections describing proposed behavior are not evidence of shipped behavior. The current implemented summary/compaction contract is recorded in Sections 5–6, 9, 15–19, and the current implementation decision section; older proposals that conflict with those sections are superseded.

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

The implemented summary representation is per-message. A saved summary is a derived artifact associated with one canonical user or assistant message and its source fingerprint. It is not a canonical message and does not replace the source row.

Strategy 1 creates a summary for the incoming current user message before inference and may create one for the final completed assistant response after inference. It does not backfill older messages. A later inference may reuse valid saved summaries for eligible historical messages.

Strategy 3 deterministically aggregates the available historical per-message summaries into one temporary inference-context message. Its sections are `CONTEXT`, `RETAIN`, and `OPEN`, with chronological `#n` references. Missing summaries are represented as `No summary available.` in `CONTEXT`; absent `RETAIN` or `OPEN` sections do not require placeholders.

The aggregate is not model-generated, is not persisted, and does not replace individual summary records or canonical history. Summary quality and the model's interpretation of the aggregate format are not guaranteed by the current implementation.

### 5.4 Historical material selection

The current implementation uses the existing eligible historical-message selection and chronological order. It does not perform relevance-based retrieval or selectively fetch older messages by semantic similarity. The latest current user message remains separate and complete. Historical messages without a usable saved summary are represented in Strategy 3's aggregate as unavailable; they are not silently backfilled during that inference.

### 5.5 Tool material

Tool definitions, assistant Tool-call messages, Tool results, and protocol metadata are context-bearing material. They need explicit accounting and preservation rules. Tool results may be large and may contain structured data that cannot safely be truncated as plain text.

## 6. Context management strategies

Context Management should support multiple strategies rather than treating truncation or summarization as the universal solution.

### 6.1 Budget allocation

The effective context capacity is reported by the loaded native model/slot. For each inference stage, Context calculates the usable input budget from that capacity, the native request's output-token limit, and the configured safety margin:

`usable_input_budget = effective_context_capacity - output_token_limit - ceil(effective_context_capacity * safety_margin_percent / 100)`

The current default safety margin is 5%. The output reserve is taken from the effective native generation settings for the current request, rather than a hard-coded fraction of context capacity. Summary-generation requests use the active chat's `max_tokens` as their output reserve and apply the same configured safety-margin calculation.

The native route formats and measures the complete candidate, including template overhead and modality processing. Context makes its accept/revise/fail decision using those native measurements; the native runtime independently enforces its hard context limit. Server token-list counts and multimodal model-position counts remain distinct metrics.

Every structural candidate change is sent through the native route again for complete formatting and measurement. A summary-generation request is separately bounded: its complete rendered prompt must fit its own input budget. An oversized individual message is not split, retried, or map/reduced by Strategy 1.

### 6.2 Recent-message retention

The implemented ordinary history-trim policy supports:

1. `maximum`: remove the oldest eligible historical message only as needed, retaining as much recent eligible history as the usable budget permits.
2. `protect_recent`: additionally protect the configured number of newest completed eligible exchanges from ordinary history trimming.

The repository template defaults to `history_retention = "maximum"` and `protected_recent_turns = 0`. The current user message and active-turn protocol material are not ordinary historical trim targets.

When Strategy 3 is active and the aggregated candidate still exceeds budget, Context first removes the oldest entry from the temporary aggregate and remeasures. This aggregate reduction is ephemeral and does not alter canonical history or saved per-message summaries. If further reduction is needed after the aggregate is exhausted, the ordinary eligible-message trim policy applies.

### 6.2.1 Context Management settings principle

When multiple reasonable behaviours have meaningful user-visible trade-offs, expose the choice as a Context Management setting rather than burying it in implementation logic.

This principle does not make every internal detail configurable:

- **User-facing policies** are candidates for settings when users may reasonably prefer different trade-offs.
- **Invariants and safeguards** remain unconditional and cannot be disabled by settings. Examples include preserving canonical history, keeping active Tool protocol coherent, and respecting the native hard context limit.
- **Implementation strategies** remain internal when they can change without altering the user's chosen behaviour or guarantees.

Maintain a candidate settings register while the architecture is being designed. Record the behaviour, available choices, trade-offs, scope, and any unresolved default. Final setting names, UI placement, persistence, and defaults can be settled when the policy set is clearer.

### 6.3 Per-message summarization and aggregation

The active production path is Strategy 1 plus optional Strategy 3, not progressive model-generated summaries of historical ranges.

**Strategy 1 — per-message summaries**

- Before inference, summarize only the incoming current user message.
- After inference, summarize the final assistant response only when the native response is completed and its finish reason is neither `length` nor `tool_calls`.
- Persist each successful summary separately from its canonical message, bound to the canonical message's source fingerprint.
- Reuse a saved summary only when its source fingerprint matches the current canonical message.
- Do not backfill older messages when a later inference encounters missing summaries.
- If summary generation fails or the complete summary request exceeds its bounded input budget, do not publish a summary. Keep the canonical message unchanged and continue through ordinary inference preparation when that candidate fits.

The summary prompt is role-aware and produces `CONTEXT`, `RETAIN`, and `OPEN` sections. Generation uses the active chat's output-token limit and the configured Context safety margin. One bounded attempt is made for one source message; there is no chunk splitting, retry, or map/reduce in Strategy 1.

**Strategy 3 — deterministic aggregation**

When `context.message_summary_aggregation_enabled` is enabled alongside `context.message_summaries_enabled`, Context loads valid summaries for eligible historical messages and aggregates them in chronological order using application code. It does not call the model.

The aggregate is one temporary user-role inference-context message with three sections:

```text
CONTEXT:
#1 ...
#2 No summary available.
#3 ...

RETAIN:
#1 ...

OPEN:
#3 ...
```

Every historical entry has a numbered `CONTEXT` line. `RETAIN` and `OPEN` include only messages with content in those sections. The current user message remains separate and complete. The aggregate is rebuilt during request preparation, is not persisted, and does not replace canonical messages or individual summary records.

### 6.4 Strategy 0 — oldest-history trim and retry

Strategy 0 is the normal fallback when the prepared candidate exceeds the usable budget or summary representations are unavailable/insufficient.

- When Strategy 3's aggregate is still too large, remove its oldest entry, rebuild it, and request a fresh native measurement.
- Once the aggregate has no remaining entries, ordinary history trimming removes the oldest eligible historical message from the inference candidate.
- Rebuild and remeasure after each removal. Stop at the first candidate that fits.
- The current user message and protected active-turn protocol material are not ordinary history-trim targets.
- If no eligible history remains and the required candidate still exceeds the usable budget, fail before inference submission.

Both aggregate reduction and ordinary history trimming affect only the current inference representation. Canonical conversation rows and saved per-message summaries remain unchanged.

### 6.5 Tool material

Tool definitions, assistant Tool-call messages, Tool results, and protocol metadata remain context-bearing material and are accounted for by native candidate formatting and measurement. The production Worker disables the legacy active-Tool-result summarization path. Active-turn protocol material is not summarized or partially removed by Strategy 1 or Strategy 3; ordinary history trimming targets eligible historical material only.

### 6.6 Strategy 2 — map/reduce (inactive)

The earlier map/reduce summarization machinery remains in the codebase but is not enabled by the production Worker path. Per-message summary generation explicitly disables map/reduce. No claim is made that map/reduce is a working or selectable production strategy.

### 6.7 Strategy ordering

The implemented order is:

1. Build the current stage candidate with the full current user message and required active-turn material.
2. Look up valid historical per-message summaries when Strategy 1 is enabled.
3. If Strategy 3 is enabled, replace represented historical messages with one deterministic aggregate; leave the current user message separate.
4. Ask the native route to format and measure the complete candidate.
5. If over budget, remove the oldest aggregate entry and remeasure while aggregate entries remain.
6. If still over budget, remove the oldest eligible historical message using the configured history-retention policy and remeasure.
7. Submit only when the native-measured candidate fits the usable budget and native hard limit; otherwise fail before inference submission.

Summary generation for the current user message is a separate one-message pre-inference operation. Final assistant summary generation occurs after a completed inference response and is persisted against the canonical assistant message.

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

## 9. Per-message summary lifecycle, provenance, and correction

Canonical conversation history remains the source of truth. Per-message summaries are optional derived records, not required Chat state.

The database stores summaries in `conversation_message_summaries`, keyed by canonical `message_id`. Each row includes the owning `conversation_id`, a 64-character source fingerprint, summary text, and creation/update timestamps. The message foreign key cascades on message deletion; the conversation foreign key cascades on conversation deletion.

Publication computes the current fingerprint from the canonical database message and checks any expected fingerprint supplied by the Worker. A summary is reusable only when the stored fingerprint and the current canonical-message fingerprint both match the expected source fingerprint. Missing, empty, stale, or unverifiable summaries are not used.

The lifecycle is:

- Before inference, the Worker checks and, if necessary, attempts to create a summary for the incoming current user message only.
- After a completed assistant response, the Worker may create a summary of the final assistant text. The API publishes it after persisting the canonical assistant message.
- Historical lookup reuses existing valid per-message summaries. It does not trigger backfill or regeneration for old messages.
- Strategy 3 aggregates those saved summaries only for the current inference candidate. The aggregate is not stored.
- If a summary cannot be created or validated, canonical history remains available and Strategy 0 provides the ordinary request-only trimming fallback.

Summary generation is bounded by the current chat's output-token limit and configured safety margin. It is one attempt per source message, without chunking or map/reduce. No summary operation mutates the canonical source message.

The read-only per-message summary viewer reports saved, missing, and stale persistence state. It does not establish whether a saved summary was selected for a particular inference; Context trace diagnostics provide the inference-side lookup, aggregation, acceptance, and trimming evidence.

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

## 15. Canonical message identity and per-message summary validity

The active canonical conversation timeline remains the source of truth for Chat history. Context preparation receives a pinned canonical source snapshot and the inference-selected message/provenance representation for the current stage. The current user message remains distinct from eligible historical messages.

The implemented summary unit is one canonical user or assistant message, not a complete user/assistant turn or a contiguous historical range.

### 15.1 Per-message source identity

Each persisted per-message summary is associated with:
- The existing canonical database message ID.
- The owning conversation ID.
- A source fingerprint computed from the canonical database message.
- The summary text and timestamps.

The source fingerprint is checked against the current canonical message before a summary is returned for use. A matching message ID alone is insufficient. The database excludes backup messages from summary lookup and summary listing.

### 15.2 Historical lookup and eligibility

When per-message summaries are enabled, Context checks eligible historical user/assistant messages represented in the current inference candidate. A valid saved summary can replace that message's representation. A missing, stale, empty, or invalid summary remains unavailable; the Worker does not generate a historical replacement on demand.

When aggregation is enabled, the available per-message summaries and missing-summary placeholders are combined in chronological message order. The latest current user message is not part of the aggregate and remains complete.

### 15.3 Canonical history and derived representation

Summary substitution, aggregation, and trimming affect only the inference candidate. They do not update or delete canonical conversation rows. Individual summary records remain associated with their original message IDs even when Strategy 3 combines them into a temporary aggregate or Strategy 0 omits an entry from one inference request.

Branching, backup/restore, edits, and other conversation transitions continue to be governed by the database's canonical message lifecycle. Summary reuse is based on the actual current message identity and fingerprint checks, not on assumptions that an earlier aggregate remains valid.

### 15.4 Concurrency and publication

Before publishing a generated summary, the database recomputes the canonical message fingerprint and compares it with the expected source fingerprint. If the canonical message changed during generation, publication is rejected. This prevents a summary generated from an older message version from being stored as current.

The implementation does not maintain a single rolling conversation summary or a complete-turn coverage manifest for Strategy 1. Its persistence granularity is one summary row per canonical message.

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

### 16.3.1 Implemented summary and trim decisions

For each inference stage, the native route processes and measures the complete candidate before Context decides whether it fits the usable input budget.

When the summary strategies are enabled, historical per-message summaries may be substituted and, when Strategy 3 is enabled, aggregated into one temporary context message. If the candidate remains over budget, Context removes the oldest aggregate entry and requests a fresh native measurement. Once the aggregate is exhausted, ordinary Strategy 0 history trimming removes the oldest eligible historical message and remeasures after each revision.

The current user message and active-turn Tool protocol remain separate from the historical aggregate and are not ordinary history-trim targets. The production Worker does not summarize active Tool results. If required current/active-turn content cannot fit after eligible historical material is removed, preparation fails before inference submission.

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

## 18. Implemented per-message summary persistence

The implemented SQLite table is `conversation_message_summaries`. It stores one derived summary per canonical message:

| Column | Purpose |
|---|---|
| `message_id` | Primary key and foreign key to `messages(id)`, with delete cascade. |
| `conversation_id` | Foreign key to `conversations(id)`, with delete cascade. |
| `source_fingerprint` | 64-character fingerprint of the canonical source message. |
| `summary` | Derived per-message summary text. |
| `created_at` | Creation timestamp. |
| `updated_at` | Last update timestamp. |

The table is additive schema migration version 15. Canonical message content remains in the existing `messages` table. There is no single conversation-level summary row, summary-range manifest, artifact revision, or Strategy 3 aggregate row in this implementation.

## 19. Per-message source fingerprint validation

The database uses the shared `_message_fingerprint` helper to compute a fingerprint from the canonical message representation. Summary publication recomputes the fingerprint from the current database row and compares it with the Worker-supplied expected fingerprint before writing.

Summary lookup independently recomputes the current canonical message fingerprint and returns the saved summary only when:
- the message exists as a non-backup canonical user or assistant message;
- the stored summary fingerprint matches the expected source fingerprint;
- the current canonical message fingerprint matches that same expected fingerprint; and
- the stored summary is non-empty.

The fingerprint is an integrity/version check for one canonical message. The implementation does not use the earlier proposed conversation-level contiguous-turn coverage manifest for per-message summaries.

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

### 20.5 Per-message summary generation

Per-message summary generation is performed by the already-awake selected Worker model through the Worker backend's bounded summary-generation path. It does not use Tools and does not load or wake another model.

The summary request has its own input budget, uses the active chat's `max_tokens` as its output reserve, and applies the configured Context safety margin. The complete rendered summary request must fit. One source message is summarized per attempt; no chunk splitting, retry, or map/reduce is used. A failed or over-budget attempt does not publish a partial summary and leaves the canonical source message unchanged.

The incoming current user message is the only pre-inference summary-generation target. The final assistant response may be summarized after a completed native turn and then persisted against the newly appended canonical assistant message.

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
