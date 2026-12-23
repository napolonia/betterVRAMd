# P8.6 Context Summarization (TEMP)

**Status:** Groups A-G are complete and user-verified. Group H live model verification remains pending.

**Branch:** `vmm-sleep-wake`

**Architecture:** [Context Management Architecture (TEMP)](CONTEXT_MANAGEMENT_ARCHITECTURE_TEMP.md)

**Foundation:** [P8.5 Context Budgeting and Request-Only Compaction](CONTEXT_P8_5_BUDGETING_COMPACTION_SLICE_TEMP.md)

## 1. Purpose

Define the next Context Management capability: bounded, provenance-aware summarization as a shared reduction mechanism for context that cannot fit in its original form.

The same agreed summary contract applies to both:

1. **Completed historical Chat turns**, which may be represented by summaries during preparation of a later inference request.
2. **Tool results accumulated in the active assistant turn**, which may be represented by summaries when a Tool-resumed inference stage cannot fit while preserving the active exchange verbatim.

These are different source lifecycles, not different reduction strategies. Do not design a separate Tool-result truncation or reduction contract. Tool-result reduction uses a summary.

This slice now includes the ordered implementation tasklist in Section 11. The tasklist is the execution checklist for P8.6; the main architecture remains the source of truth for behavior and invariants.

## 2. Established foundation

P8.5 established and tested the initial per-stage budgeting and request-only historical compaction foundation:

- Every native inference stage is budgeted using native runtime measurements.
- The complete formatted request is revalidated after each candidate revision.
- Oldest eligible completed Chat turns can be compacted from the request representation.
- Canonical Chat history remains unchanged.
- The current request and active-turn additions remain protected.
- Active Tool-call/result protocol is kept coherent.
- If protected content cannot fit after eligible historical compaction, preparation fails before inference submission.
- Managed policy and pass-through compatibility are configurable.

The live checks also exposed the remaining limitation: a large active Tool result can consume the remaining context after historical turns have already been compacted. P8.5 correctly fails rather than silently cutting active-turn content.

The next capability must build on this foundation, not replace or weaken it.

## 3. Shared summary contract

A summary is a derived, explicitly identified representation of source material. It is not a canonical message, a verbatim transcript, or a replacement for the original source.

The shared contract must define:

- **Source identity and provenance:** exactly what source material the summary represents.
- **Purpose and scope:** what information the summary is intended to preserve for the next inference.
- **Bounded generation:** limits for summary input, output, and work; summary generation itself must not cause recursive or unbounded context growth.
- **Representation:** a structured or otherwise reliably delimited summary that the model can distinguish from original source content.
- **Fidelity:** preserve material facts, values, identifiers, constraints, relationships, and uncertainty needed for the source's intended use. Do not invent missing information or upgrade uncertain statements into facts.
- **Validation:** verify that the summary corresponds to the intended source and is complete enough for its declared purpose before using it.
- **Failure behavior:** if summary generation or validation fails, do not use a partial or unverified summary. Fall back to the already-established safe request-only compaction behavior, or fail preflight if mandatory content still cannot fit.
- **Original preservation:** source messages and full Tool results remain intact in their owning canonical or execution state. Reduction changes only the inference representation.
- **Observability:** diagnostics describe the operation and accounting without logging full prompt or Tool-result contents unnecessarily.

The same contract and quality guarantees apply regardless of whether the source is historical Chat material or an active Tool result. Source-specific lifecycle and storage rules remain distinct.

## 4. Source-specific lifecycle

### 4.1 Completed historical Chat turns

Historical summaries represent ordered, complete, eligible canonical turns.

- Canonical active Chat history remains the source of truth.
- Summary coverage must be traceable to the exact ordered source messages and their content/revision state.
- Only complete eligible turns may be covered.
- Recent turns remain verbatim according to the selected retention policy.
- A saved summary is optional and reusable only when its source manifest proves it is current.
- Edits, eligibility changes, attachment/document changes, branch creation, backup/restore, and other source transitions must follow the invalidation and rebuild rules in the architecture.
- A Chat without a saved summary must remain fully usable.
- Summary generation is demand-driven during inference preparation, not background maintenance or post-inference work.

The summary may be persisted as derived conversation-scoped state only after the schema, source manifest, concurrency, invalidation, and recovery rules are settled.

### 4.2 Active-turn Tool results

Tool-result summaries represent one or more complete Tool results accumulated in the currently pending assistant turn.

- Preserve the original complete Tool results in their existing execution/canonical ownership.
- Preserve assistant Tool-call messages, call identifiers, result association, status, ordering, and all protocol metadata required to resume the pending turn.
- The model-facing representation may substitute a validated summary for the full result content when required by context pressure.
- A summary must identify which Tool result(s) it represents and must not blur results from different calls or Tools.
- Do not summarize an incomplete, pending, failed, or unavailable result as though it were complete.
- Do not convert an active Tool exchange into historical Chat summary coverage.
- The active logical turn and its pinned canonical source snapshot remain unchanged through every pause/resume stage.
- The reduced representation must remain available for subsequent stages of that same pending turn, subject to its source validity and lifecycle.
- The final assistant outcome becomes canonical history only when the logical turn completes. A later inference may then summarize that completed turn under the historical lifecycle rules.

If a later stage needs details omitted from the current summary, Context Management uses the preserved original Tool result as the source for a further bounded summary under the same shared contract. This is application-managed preparation from the existing result; it does not add a model-callable retrieval Tool or a separate retrieval subsystem.

## 5. Preparation and execution boundary

Summarization occurs inside Worker-owned Context Management, during preparation of an inference stage, after the Scheduler has selected and awakened the Worker.

- Context Management must not load or wake another model.
- The selected Worker model is the summary producer unless the architecture is explicitly revised in a separately reviewed decision.
- Summary generation is itself inference work and must have a bounded input/output budget.
- The summary operation must not recursively invoke unbounded summarization.
- After a summary changes the candidate representation, rebuild the complete structured request, reapply the native chat template and multimodal processing, and obtain fresh native measurements.
- The native route remains authoritative for processed prompt measurements and hard context enforcement.
- Context Management remains responsible for the usable-budget policy and accept/revise/fail decision.
- Revalidate every stage, including every Tool-result resume. A successful previous stage does not prove that the next stage fits.

No Scheduler, Manager, Worker, Toolbox, or model lifecycle ownership changes are in scope.

## 6. Reduction ordering

The existing conservative strategy remains the starting point:

1. Preserve required instructions, current user request, and active-turn protocol.
2. Preserve the active Tool exchange structurally and keep original results intact in execution state.
3. Compact eligible completed historical turns oldest-first.
4. If the candidate still does not fit, summarize eligible historical material under the shared summary contract.
5. If the active Tool result content is still the source of context pressure, summarize eligible completed Tool results under that same contract.
6. Rebuild and remeasure the fully formatted candidate after each structural change.
7. Submit only when both the managed usable budget and native hard limit pass.
8. If required material still cannot fit, fail before inference submission.

Implement the strategy ordering defined by Section 6.7 of the main Context Management Architecture. Any implementation detail that appears to conflict with the pinned-snapshot or summary-budget constraints must be resolved against that architecture before code is changed, never by arbitrary truncation or by weakening active protocol preservation.

## 7. Settled design contract

The design decisions for this slice are recorded in [Context Management Architecture (TEMP)](CONTEXT_MANAGEMENT_ARCHITECTURE_TEMP.md), including the shared summary contract, bounded generation, active Tool-result lifecycle, preservation/re-summary behavior, historical summary persistence, failure behavior, and diagnostics.

The implementation must carry those decisions forward without reopening them:

- One shared summary contract and summarization mechanism applies to historical Chat material and active Tool results. Their provenance, eligibility, ownership, and lifecycle remain source-specific.
- Summaries are derived model-facing representations. Canonical Chat history and original complete Tool results remain unchanged.
- Only complete eligible historical turns and complete available Tool results may be summarized.
- Active Tool call/result identity, pairing, status, ordering, and protocol structure remain intact. A Tool-result summary does not become historical coverage until the logical assistant turn completes and is persisted.
- Summary generation is demand-driven during per-stage inference preparation, using the already-awake selected Worker model. It has bounded input/output and cannot recursively trigger unbounded summarization.
- If a later stage needs detail absent from an active Tool-result summary, Context Management uses the preserved original result as the source for a further bounded summary. No model-callable retrieval Tool or separate retrieval subsystem is introduced.
- Every changed candidate is rebuilt through the complete native route and remeasured. If summarization is unavailable or invalid, use the established request-only history-compaction fallback; fail before submission if mandatory content still cannot fit.
- Historical summary persistence and invalidation follow the main architecture. Summary state is optional and rebuildable from canonical history.

This slice is responsible for translating the settled architecture into implementation boundaries and acceptance tests, not inventing alternate policies.

## 8. Required design outputs

Before implementation begins, this checkpoint should produce:

1. A focused implementation slice plan that follows the settled main architecture.
2. Explicit source adapters/lifecycle boundaries for historical Chat turns and active Tool results.
3. A bounded summary-generation flow using the selected Worker model, with recursion prevention.
4. Native route reprocessing and fresh measurement after each candidate revision.
5. Preservation and bounded re-summary behavior for original active Tool results.
6. Historical summary persistence/invalidation integration points.
7. A failure matrix, content-free diagnostics, and focused acceptance tests.

## 9. Out of scope

- Implementing summarization in this checkpoint.
- Arbitrary truncation or generic token clipping of Tool results.
- Destructive modification or deletion of canonical messages or original Tool results.
- A separate Tool-result reduction contract.
- Vector databases, embeddings, semantic retrieval, or automatic Library retrieval.
- A separate summarization model/service.
- Background summary maintenance.
- Changes to Scheduler/Manager/Worker/Toolbox ownership.
- Changes to model context size or VRAM admission policy.
- Broad refactoring unrelated to the agreed Context Management architecture.

## 10. Review gate

This document is a slice-level implementation plan derived from the settled main Context Management Architecture. Review should focus on whether the implementation groups and acceptance tests faithfully implement those decisions. Do not reopen the shared summary contract or introduce a separate Tool-result reduction/retrieval strategy.

Implementation proceeds group by group in Section 11. Each group is a checkpoint: inspect the relevant existing path, make the smallest coherent change, add focused tests, run those tests, review the diff, and only then mark the group complete. Do not mark a task complete based solely on code being present.

## 11. Ordered implementation tasklist

The groups below are the execution order for P8.6. Keep changes incremental and preserve the P8.5 behavior throughout. Existing P8.5 budgeting, native validation, request-only history compaction, Worker session lifecycle, and diagnostics are the foundation; do not reimplement them.

### Group A — Implementation reconnaissance and contract mapping

- [x] Audit the current P8.5 Context session, candidate/provenance representation, Worker executor, summary-inference-capable backend path, persistence adapter, and native stage revise/reprocess path.
- [x] Map each architecture contract to its existing implementation point or the specific missing implementation point. Record file/function ownership in this slice before changing code.
- [x] Confirm the summary-generation call can use the already-awake selected Worker model without entering the managed native model-turn preparation loop.
- [x] Confirm the source identities available for historical messages, attachments/documents, completed Tool results, logical turn, conversation, stage, and candidate revision.
- [x] Confirm how a revised candidate replaces messages and aligned provenance, then re-enters the complete native route for fresh template/media processing and measurement.
- [x] Record any genuine mismatch between implementation and architecture. Resolve only implementation mapping here; do not reopen settled product behavior.

#### Group A source-to-code map

| Contract / responsibility | Existing implementation | P8.6 work still required |
|---|---|---|
| Execution-time canonical source refresh | `vramd/api/server.py::_prepare_queued_conversation_context()` | Consume its pinned source snapshot; do not reconstruct canonical identity from model-facing messages. |
| Canonical message identity, turn eligibility and fingerprints | `vramd/context/source_manifest.py::build_context_source_snapshot()`; `ConversationDatabase.get_context_source_snapshot()`; `select_context_messages_from_snapshot()` | Reuse existing DB message IDs, ordered coverage, fingerprints, turn outcomes and dependency revisions for persisted summaries. |
| Stage candidate and aligned provenance | `vramd/api/server.py::_prepare_queued_conversation_context()`; native `context_prepare` event; `ManagedContextSessionStore._prepare()` | Add derived summary coverage to candidate preparation without changing canonical messages or the pinned manifest. |
| Per-turn state, stage/revision correlation and candidate replacement | `vramd/worker/context_session.py::ManagedContextSessionStore`; `replace_candidate()` | Extend session state for summary use and transient active Tool-result summaries; keep stage and source checks intact. |
| Current budget and oldest-first compaction | `vramd/worker/context_policy.py::validate_measurements()`, `usable_input_budget()`, `choose_oldest_removable_turn()`, `revised_candidate_without_turn()` | Preserve P8.5 behavior and integrate summary steps in the architecture's ordered reduction strategy. |
| Worker event execution | `vramd/worker/context_executor.py::ContextEventExecutor`; constructed by `WorkerProcess.start()` in `vramd/worker/process.py` | Run summary work only on this separate executor thread, never on the IPC reader callback. |
| Same-Worker summary inference | `vramd/inference/llama_cpp.py::LlamaCppBackend.generate_messages()` → `_generate_chat_completion()` → ordinary `chat_completion` IPC request | Add a dedicated bounded, Tool-free summary call contract. Do not call `model_turn`, which would re-enter Context preparation. |
| IPC multiplexing and ordinary inference | `vramd/worker/ipc.py::WorkerIPCClient`; native `server-ipc.cpp` model-turn dispatcher | Existing IPC supports independent pending requests. Runtime confirmation of sequential summary progress remains part of live verification. |
| Native stage reprocessing | `server-ipc.cpp` handles a `revise` decision by replacing messages/provenance, incrementing candidate revision and continuing the route loop. `server-context.cpp` performs template/media/token processing and calls validation before `rd.post_tasks()`. | Every summary revision must return structured messages and aligned provenance; native route must reprocess the full candidate and emit fresh measurements. |
| Durable Tool execution result | `ConversationDatabase.create_tool_event()`, `update_tool_event()`, `get_tool_event()`, `list_tool_events()`; `tool_events.result_json` stores completed results. | Resolve complete result sources by original Tool event and call identities; exclude non-completed statuses. |
| Active Tool-call/result association | `vramd/worker/turn_registry.py::LiveWorkerTurnRegistry`; API Tool-result recording and native continuation protocol | Preserve the call ID, Tool event ID, status, order and native protocol. The active native continuation is not historical coverage. |
| Historical summary persistence | No derived-summary table/adapter exists. `ConversationDatabase` is schema version 13 and owns canonical messages and operational Tool events. | Add conversation-scoped derived summary storage, manifest validation, atomic publication and invalidation/rebuild behavior. |
| Database lifecycle integration | `VRAMdManager.conversation_database` is lazy; `LifecycleController` constructs workers through its factory; `WorkerProcess` currently constructs its own in-memory session store. | Inspect/inject a narrow derived-context persistence adapter through the existing Worker factory without moving canonical history ownership or coupling Context Management to Manager lifecycle. |

#### Confirmed execution details

1. **Summary inference path:** the existing backend's `generate_messages()` performs normal template/tokenization preparation and submits an ordinary `chat_completion` request. With no Tools supplied, this is Tool-free. It is structurally separate from `run_model_turn`, which is the only entry that creates the managed native Context stage loop.
2. **No slot reservation at the Context gate:** native `server-context.cpp` builds and processes the candidate, invokes the Context validation callback, and only calls `rd.post_tasks()` after an `accept`. The waiting candidate has not reserved a llama slot. The architecture's Section 20.5 therefore matches the inspected route: a bounded ordinary summary request can use the already-awake Worker sequentially, including with one parallel slot. Runtime confirmation remains required.
3. **Reader/executor boundary:** `WorkerIPCClient` multiplexes independent pending requests. Context events are enqueued by the IPC reader and handled by `ContextEventExecutor`; the executor can issue the ordinary inference request and then submit the correlated Context reply.
4. **Revision behavior:** a validation `revise` replaces the candidate and aligned provenance, increments `candidate_revision`, and restarts the complete native route. The route re-renders the template and reprocesses text/media before fresh validation. No already-processed task is reused.
5. **Historical source identity:** the API refresh already builds a canonical source manifest from DB rows before resolving inference payloads. It retains DB message IDs, ordered positions, eligibility/outcome, fingerprints and attachment/document dependency revisions. System/developer instructions and transient Tool protocol remain separate provenance categories.
6. **Tool source ownership:** completed operational results are available from `tool_events` by durable event ID, while the active native continuation is correlated by logical turn and `tool_call_id`. The assistant's persisted Tool protocol is the historical inference replay source after turn completion; operational Tool-event rows alone are not a substitute for that protocol.
7. **Persistence gap:** there is no summary persistence adapter yet. The canonical database is schema v13. Worker creation is currently owned by `LifecycleController` via its worker factory, while the Manager's canonical ConversationDatabase is lazily initialized. The narrow derived-context adapter injection point must be designed without changing ownership boundaries.

**Group A exit gate:** Complete. The source-to-code map exists, same-Worker bounded summary inference has a confirmed implementation path, and the native revise/reprocess boundary is understood. No source code or tests were changed in Group A.

### Group B — Shared summary contract and bounded generation

- [ ] Define the shared internal summary input/output representation, including source type, exact source identity/coverage, purpose, provenance, and explicit summary boundaries.
- [ ] Implement one summarization mechanism usable by both completed historical Chat material and active Tool results.
- [ ] Bound summary input, requested output, and generation work using the selected Worker's available context and generation budget.
- [ ] Ensure summary generation is Tool-free and cannot recursively enter Context summarization or the native managed model-turn stage loop.
- [ ] Make summary output distinguishable from original messages/results and preserve material facts, values, identifiers, constraints, relationships, chronology, and uncertainty.
- [ ] Validate that the returned summary belongs to the requested source and satisfies the declared output contract before it can enter a candidate.
- [ ] Reject empty, malformed, incomplete, uncorrelated, or otherwise invalid summary output. Never use partial output as a successful summary.
- [ ] Keep original source material unchanged and available to its owning subsystem.
- [ ] Add focused unit tests for bounded inputs/outputs, provenance, fidelity constraints, validation, recursion prevention, and generation failure.

**Group B investigation checkpoint (in progress):**

- `LlamaCppBackend.generate_messages()` is not a drop-in summary API. With no Tools/reasoning options it renders and tokenizes the chat template, then calls `generate(prompt)`, which uses the ordinary text-completion IPC command. Its structured `chat_completion` branch is selected only when reasoning controls or Tools are supplied.
- The P8.6 contract requires a Tool-free ordinary `chat_completion`, not `model_turn`. A dedicated backend summary method is therefore needed; do not force Tool or reasoning options merely to reach the chat-completion branch.
- `generate_messages()` also removes whole oldest turns until its prompt fits, and compares against `config.context_size`. A summary operation must never silently discard part of its source, and must respect the effective `slot_context_capacity` from the native validation event rather than assuming configured context size equals slot capacity.
- The summary path should render the exact chat template, account for the complete rendered prompt, enforce explicit input/output bounds against the effective slot capacity, then submit a Tool-free `chat_completion` request. An oversized single summary input must fail as a whole; it must not be clipped or reduced by the generic whole-turn trimming loop.
- The dedicated method must be invoked by the Worker-owned Context executor while the native candidate is waiting before task submission. It must not call `run_model_turn`, create a second Context stage, or modify the canonical/source messages.

**Group B implementation checkpoint (complete):**

- Added `LlamaCppBackend.generate_summary()` in `vramd/inference/llama_cpp.py`. It accepts only system/developer/user messages, preserves the complete source, enforces caller-supplied input/output budgets against the effective slot capacity, and submits a Tool-free ordinary `chat_completion`. It does not call `generate_messages()`, `generate()`, or `model_turn`.
- Added a native input-accounting response field, `model_position_count`, alongside existing `input_tokens` in `server_routes::handle_count_tokens()` (`tools/server/server-context.cpp`). The value is `server_tokens::pos_next()`, preserving the distinction between server token-list count and model positions.
- Exposed the existing chat input-token handler over the existing Worker IPC command path as `chat_completion_input_tokens` in `tools/server/server-ipc.cpp`. No new socket, route, or parallel slot is introduced. The route applies the same chat parsing/template and MTMD processing as ordinary chat completion, but submits no inference task.
- Added the backend IPC mapping and summary preflight. It rejects missing/invalid native accounting and uses `model_position_count`, not `input_tokens`, for the effective slot budget.
- Added `vramd/context/summarization.py`: a common `ContextSummarizer`, source-bound artifact envelope, strict JSON output validation, request correlation, explicit completion/limitations checks, and shared handling for `historical_chat` and `active_tool_result`.
- Added focused tests in `tests/test_llama_cpp_chat.py` and `tests/test_context_summarization.py` for text and multimodal preflight, position-count budgeting, IPC mapping, bounded inputs/outputs, provenance binding, malformed/partial output, and duplicate JSON keys.
- **Not yet integrated:** WorkerProcess/ContextEventExecutor does not yet construct or invoke the shared summarizer. Historical and active Tool source adapters, persistence, and session integration remain later groups.
- **Execution status:** user-reported focused Python verification passed: `tests/test_llama_cpp_chat.py` and `tests/test_context_summarization.py`, **79/79**. Native `test-server-ipc` CTest passed (**1/1**), and the subsequent `cmake --build build-cuda --target llama-server -j2` completed successfully, linking `bin/llama-server`. No application runtime/inference verification has occurred. The test correction is committed as `6b44f44efe5656984f69ae5eb70fb00a26f072fd`.

**Group B exit gate:** A single bounded, validated summary mechanism exists and can be exercised independently of historical persistence and Tool continuation.

### Group C investigation checkpoint (in progress)

The architecture and current persistence/source code have now been inspected. The following existing contracts are confirmed:

- `ConversationDatabase` is the canonical owner and currently uses schema version 14. Its migrations run inside `BEGIN IMMEDIATE`; canonical tables include conversations, messages, attachments, message request links, Tool events and backup metadata.
- `get_context_source_snapshot()` captures the active timeline (`is_backup = 0`) and request links in one SQLite read transaction. `select_context_messages_from_snapshot()` applies the existing complete-turn eligibility/recovery rules. Do not create a second turn-eligibility implementation.
- `_eligible_branch_prefix()` excludes incomplete/unanswered turns and retains the established partial-failure recovery behavior. Historical summary coverage must be built from complete eligible logical turns, never an arbitrary message slice.
- The API's execution-time refresh in `_prepare_queued_conversation_context()` resolves the authoritative selected source rows, materializes image/document inputs, collects dependency revisions, then calls `build_context_source_snapshot()`. The current source manifest is versioned and fingerprints database message ID, role, content and persisted structured Tool protocol; dependency metadata includes attachment SHA/size/MIME and document source/materialized-text revisions.
- Library documents are saved into canonical message content as verified text snapshots. Their message fingerprint therefore preserves the actual inference text even if the original Library file is later removed. Image attachments remain separately managed, conversation-owned dependencies and must still resolve to the same stored revision before a summary is reused.
- Branch creation makes a new conversation with newly copied message IDs, so derived context must not be copied by conversation ID. The parent remains unchanged; the branch starts without a summary unless a future verified remapping is explicitly implemented.
- Backup/preserve-continuation and restore change the active timeline of the same conversation. The architecture requires invalidation after the transition commits and forbids reviving an old summary merely because restored message IDs reappear. This needs an explicit timeline-generation guard in addition to deleting/clearing the current record, so a summary generation already in flight cannot publish across a backup/restore cycle.
- Ordinary edits and eligibility changes can be detected through message fingerprints and current active membership. New completed turns appended after the covered contiguous segment do not by themselves invalidate a valid summary.
- The Manager lazily constructs `ConversationDatabase`, and `LifecycleController` owns Worker construction through its factory. The lazy adapter is now injected into the default `WorkerProcess` only when managed Context mode is configured. Custom no-argument `worker_factory` implementations remain untouched and are responsible for any custom Worker integration.

**Group C design constraints before implementation:**

1. Add derived summary storage as a separate conversation-scoped table in `ConversationDatabase`, not as message rows or Tool events. It must cascade on conversation deletion and remain optional/rebuildable.
2. Persist the complete summary artifact plus the exact ordered source-coverage manifest and its schema/rules/fingerprint versions. Store only covered older complete turns; exclude the current user turn, request instructions, Tool definitions and transient active-turn additions.
3. Publish atomically only after rechecking the covered messages against the current active timeline and validating their fingerprints/dependencies. Do not use `updated_at`, max message ID or a high-watermark as a substitute for source coverage.
4. Protect against stale concurrent writers. A candidate generated from a superseded covered source must not overwrite a newer valid artifact. Backup/restore requires a monotonic timeline generation captured with the source snapshot and checked during publication, so restoring the same IDs cannot make an old in-flight result valid again.
5. Invalidate in the same SQLite transaction as backup/preserve-continuation and restore. For other source edits, rely on manifest verification at reuse/publication and treat any unverifiable state as a cache miss. Never make inference depend on a stored summary being available.
6. Keep summary generation out of this persistence checkpoint. Worker injection is required only to expose the narrow lazy read/publish adapter; do not move database ownership or summary-generation policy into Manager/Lifecycle.

**Unresolved implementation detail:** the current request `context_source` manifest is built from the selected messages for that request and includes the current user entry. The persistence adapter must accept a deliberately narrowed coverage manifest containing only the older complete turns actually summarized; it must not persist the whole request manifest as if every entry were summarized.

### Group C implementation checkpoint — persistence foundation authored

**Application repository:** `napolonia/betterVRAMd`, branch `vmm-sleep-wake`.

Implementation commits:
- `7fc15b32bcc887abbee9071ef716f013f5d54a35` — schema v14 and initial derived-summary persistence API.
- `4b77c1b23e379b4cc27a1af68e8b951d2ebdee1e` — dependency-manifest validation and migration hardening.
- `5e1225a90c5315ccb91642a4b30366168a2849f8` — focused persistence tests.
- `761abdaee728033d89fca70e1c9ee1d893d83429` — update schema-version expectations in database tests.
- `da6211403420d30c8c2eb0274b227a2d79258479` — require exact canonical message identity, completed assistant outcome and image dependency coverage.- `a50275d73a89f3287d6c3e323845c13433c1670a` — test managed image dependency revision validation.
- `bcb7c7efae7c34f5ad503079a4bf7da0b4f3d1da` — update the legacy schema migration assertion to expect v14.
- `2e0d8609362aad0dc029c1984879508a052a4c95` — verify that each covered assistant row is linked to its preceding user turn by request identity.
- `09f25f21dee390956c32771f72f5aa62672d51ef` — give persistence fixtures explicit canonical user/assistant turn identities.
- `93c98cdc1a85905be70f18c524b91c8d2c6d1e10` — make malformed persisted attachment references a fail-closed cache miss.
- `7e919ec373537483ee099817541e3d26f1bb400b` — fix the two failures from the first user-run focused persistence test.
- `ff3b1dab04d8e77b46b0a1e17f56d923f8c4e0ad` — verify document dependency revisions against persisted Library snapshots and require contiguous message positions in summary coverage.
- `99b5b549c4fac466a0d618c8a27fe3b5daf6ba17` — add regression tests for non-contiguous coverage and mismatched Library document revisions.
- `8293828b5d6d0aa120b8b2fa55e96c32953fb030` — add the hashing import used by the document dependency fixture.

**Files changed:**
- `vramd/db/database.py`
  - Bumped `ConversationDatabase.SCHEMA_VERSION` to 14.
  - Added `conversations.context_generation` and conversation-owned `conversation_context_summaries` storage with cascading deletion.
  - Added `get_context_summary()`, `publish_context_summary()`, and `invalidate_context_summary()`.
  - Summary reads and writes verify source-manifest versions, exact active message IDs/positions/roles/client identities/fingerprints, persisted request/client-ID user/assistant pairing, completed-turn outcomes, eligible-turn rules, and exact managed image-attachment revisions. Library-document dependencies are reconstructed and verified against the exact canonical materialized snapshot, including PDF extraction metadata; image dependencies are verified against the conversation attachment row.
  - Publication uses `BEGIN IMMEDIATE`, checks the captured timeline generation, and refuses to replace a still-valid summary with equal or broader coverage.
  - `get_context_source_snapshot()` now returns the captured timeline generation.
  - Backup-preserving edits and backup restore increment the generation and delete the derived summary in the same transaction as the active-timeline transition. Ordinary source edits are detected through coverage fingerprint/membership verification; later appended turns do not invalidate an unchanged covered segment.
- `tests/test_conversation_database.py`
  - Added migration/table assertions and focused round-trip, source-staleness, incomplete-coverage, stale-writer, and backup/restore generation tests.
  - Updated schema-version assertions to 14.

**First user verification (reported 2026-12-22):** `.venv/bin/python -m pytest tests/test_conversation_database.py tests/test_context_source_manifest.py` collected 62 tests and reported 60 passed, 2 failed. Failures:
- `test_schema_v11_migration_preserves_existing_conversation_backups` expected schema 13; corrected assertion to schema 14.
- `test_newer_summary_coverage_cannot_be_overwritten_by_older_writer` had a fixture assistant message without the canonical client-message identity required by coverage verification; added `client_message_id="assistant-user-1"` to match its preceding user turn.

Fix commit: `7e919ec373537483ee099817541e3d26f1bb400b`.

**Successful user verification (reported 2026-12-22):** The user reran `.venv/bin/python -m pytest tests/test_conversation_database.py tests/test_context_source_manifest.py`; all **62 tests passed** (54 database tests and 8 source-manifest tests). This clears the two failures from the first run. No runtime or inference integration has been added. Group C remains open pending source review and completion of its remaining integration-facing persistence contract work.

**Source-review checkpoint (2026-12-22):**
- Confirmed: append-only later turns preserve a valid earlier covered segment; source edits are caught by message fingerprints/coverage membership; backup-preserving edits and restore atomically advance the timeline generation and clear summary state; branches receive new conversation identity and do not inherit the parent's summary row.
- Corrected: summary coverage now rejects position gaps between covered messages. Library-document dependencies are now compared against the exact saved message snapshot, including materialized text digest/size and PDF extraction method; dependency mismatch or missing snapshot fails closed.
- Added focused regression tests for skipped-message coverage and mismatched Library-document dependency metadata. These additions have not yet been run by the user.
- Recent-verbatim policy review correction (2026-12-22): the policy is already configured and wired in P8.5. `VRAMdConfig` exposes `context_history_retention` (`maximum` or `protect_recent`) and `context_protected_recent_turns`; `WorkerProcess` passes both to `ManagedContextSessionStore`; the session passes them to `choose_oldest_removable_turn()`. Do not add a second policy or persistence default. The persistence layer should validate the exact complete-turn coverage selected by Context policy, while the Worker adapter supplies that selected coverage and its source manifest.
- The lazy persistence adapter is implemented and exposed through `ManagedContextSessionStore`; its new focused tests are pending user execution. It is not yet called by historical summary selection/generation in the per-stage preparation flow.

**Important boundary:** Persistence accepts a narrowed historical coverage manifest. It rejects current-user entries, incomplete user/assistant pairs, position gaps, and dependency mismatches. Worker injection, summary source selection, recent-verbatim policy wiring, and Context executor integration remain outside this checkpoint.

**Focused user-run command:**

```bash
.venv/bin/python -m pytest tests/test_conversation_database.py tests/test_context_source_manifest.py
```

### Group C integration boundary review (2026-12-22)

- User-run focused verification after the `re` import fix: `.venv/bin/python -m pytest tests/test_conversation_database.py tests/test_context_source_manifest.py` — **64 passed in 1.04s** (56 database tests, 8 source-manifest tests).
- Confirmed ownership path: `VRAMDManager.conversation_database` lazily constructs the canonical `ConversationDatabase`; Manager passes `dependencies.worker_factory` to `LifecycleController`; LifecycleController creates Workers through its worker factory; `WorkerProcess` owns `ManagedContextSessionStore` and `ContextEventExecutor`.
- Confirmed policy path: `VRAMdConfig.context_history_retention` and `context_protected_recent_turns` are passed by `WorkerProcess` into `ManagedContextSessionStore`, and the session passes them into `choose_oldest_removable_turn()`. Recent-verbatim policy is therefore already wired; no new policy or default is required.
- Persistence boundary: `ConversationDatabase` owns durable summary rows and verifies the supplied manifest against canonical history and saved attachment/document revisions. It should not select a different recent-turn policy. Context must provide only the contiguous, complete, eligible historical coverage selected by the configured Worker policy.
- Adapter implementation is now complete: `ContextSummaryPersistenceAdapter` exposes verified `load` and generation-guarded `publish`; Manager supplies the canonical database lazily through LifecycleController to default managed Workers; `ManagedContextSessionStore` forwards both operations. It does not instantiate a second database or change ownership. Custom no-argument Worker factories remain unchanged.
- The adapter does not yet select historical coverage or trigger summary generation/reuse during per-stage preparation. Those operations belong to Group D and must use the existing configured recent-turn policy; persistence remains policy-neutral.
- Group C remains open pending user-run adapter/Worker regression tests and final source review. No summary generation or inference-stage consumption has been implemented.
### Group C lazy Worker adapter implementation (2026-12-22)

Implementation commits on `vmm-sleep-wake`:
- `3301b72abbf0203590c2f11a09a364e413151c9c` — add `ContextSummaryPersistenceAdapter` with lazy database resolution and narrow `load` / `publish` methods.
- `28c90299961d54cd181d905c171bb802ef778bff` — expose persisted summary load/publish through `ManagedContextSessionStore` without making persistence mandatory.
- `dd40bbbc2dcc2d78bfbc4db410f79ee864632f04` — inject the adapter into managed `WorkerProcess` instances when a database provider is supplied.
- `618cf467a0656c406f9f7af961c51865caba9d9e` — pass the optional provider through `LifecycleController`'s default Worker factory.
- `4ecc416164fc6797c80c03161a32e650385764e1` — wire Manager's lazy `conversation_database` property as the provider.
- `35e58ee1a16f92d1350a50f33fdc0ba0215b23ef` — preserve legacy Worker constructor compatibility when no provider is supplied.
- `f1845a161c042e6608481d18b4f5d829446d70db` — inject the provider only when `context_management_mode == managed`.
- `9c6bebdd980a0005b56f9e4c01095251a60b0d3a` — add adapter delegation and Manager/Worker lazy-initialization tests.
- `999b41fe7053468911c8a09c89f8a07f00d78973` — cover ManagedContextSessionStore forwarding for summary load and publish.
- `1d10317b4cc65d802ac44c39dece706bb11a82ae` — make unavailable optional summary storage a cache miss / failed publication rather than an inference-blocking error.
- `c17e56151f59ec7e8ccb49887742b4df74445498` — test unavailable-storage fallback.

Files changed:
- `vramd/context/persistence.py`: `ContextSummaryPersistenceAdapter` resolves the Manager-owned DB only when `load()` or `publish()` is called; forwards expected timeline generation and exact source manifest. Unavailable storage is treated as a cache miss or failed optional publication, never as an inference prerequisite.
- `vramd/core/manager.py`: supplies a lambda returning `self.conversation_database` only for managed Context mode.
- `vramd/core/lifecycle.py`: carries the provider into default Workers while retaining the existing no-argument custom `worker_factory` contract and legacy one-argument `WorkerProcess(config)` path when no provider is supplied.
- `vramd/worker/process.py`: creates the adapter only for managed Context mode and passes it into `ManagedContextSessionStore`.
- `vramd/worker/context_session.py`: exposes `load_persisted_summary()` and `publish_persisted_summary()`; absence of an adapter remains a cache miss/no-op rather than a construction-time failure.
- `tests/test_context_summary_persistence.py`: verifies lazy adapter resolution/delegation, session forwarding for both operations, unavailable-storage fallback, and that Manager/Worker construction does not initialize the database before the Context session requests a summary.

Review boundary: this completes the lazy persistence injection seam, not summary consumption or generation. Group C remains open pending user-run tests and review. Group D will select/narrow historical coverage and call the adapter during per-stage preparation; active Tool-result summarization remains Group E.
### Group C — Historical summary coverage and persistence

- [x] Implement the architecture's conversation-scoped derived-summary persistence contract using canonical message identities and ordered source coverage.
- [x] Persist enough source-manifest/fingerprint information to prove which complete eligible turns and source revisions the summary represents.
- [x] Ensure summaries cover only complete eligible turns and never cross an invalid or incomplete boundary.
- [x] Keep persistence policy-neutral and validate only complete contiguous historical coverage; Group D must select coverage using the already-configured P8.5 recent-verbatim policy.
- [x] Expose verified summary reads through the lazy Worker adapter; stale/unverifiable rows are returned as cache misses. Actual summary selection/reuse in per-stage preparation is Group D.
- [x] Implement the architecture-defined invalidation/rebuild behavior for edits, deletions/eligibility changes, attachment or document changes, branch creation, backup/restore, and other source transitions.
- [x] Handle concurrent summary generation/update without allowing an older source snapshot to overwrite a newer valid summary.
- [x] Ensure recovery, database migration, and backup/restore behavior leave canonical Chat history authoritative and summaries optional/rebuildable.
- [x] Add focused persistence, manifest, staleness, invalidation, concurrency, migration, and recovery tests (64/64 user-run database/source-manifest tests; new adapter/Worker tests pending user execution).

**Group C exit gate:** Historical summary state is durable but optional, verifiably tied to canonical source coverage, and safely rebuildable.

### Group D — Historical summarization in per-stage preparation

- [x] Integrate the shared summary mechanism into the existing P8.5 per-stage Context preparation flow.
- [x] Trigger historical summary generation/refresh only during inference preparation and only when the architecture's context-pressure strategy requires it.
- [x] Keep normal inference fully functional when no saved summary exists or summary generation cannot be performed.
- [x] Apply the architecture's ordered reduction strategy, preserving mandatory instructions, the current request, active-turn additions, and protected recent turns.
- [x] Use summaries only for eligible older completed history; retain recent original turns verbatim according to policy.
- [x] After each summary or other structural candidate change, rebuild the complete structured request and re-run native template processing, multimodal processing, and fresh native measurement.
- [x] Keep the existing P8.5 request-only compaction fallback when summary generation or validation fails.
- [x] Fail before inference submission with the existing typed budget error if mandatory content still cannot fit.
- [x] Add tests for summary reuse, summary generation under pressure, no-pressure behavior, stale/missing summary fallback, invalid-summary fallback, oldest-first coverage progression, and exact native revalidation.

**Group D exit gate:** Complete. Historical summaries participate in per-stage inference preparation as derived model-facing context only. Canonical Chat history remains unchanged, summary storage is optional, and P8.5 compaction remains the fallback.

### Group E — Active-turn Tool-result summarization

- [x] Identify complete, available Tool results in the pending logical assistant turn and associate each with its original Tool call identity and execution metadata.
- [x] Feed eligible Tool-result content through the same shared summary mechanism and quality/validation contract used for historical Chat material.
- [x] Preserve the full original Tool results in their existing execution/turn state; change only the model-facing candidate representation.
- [x] Preserve Tool-call/result pairing, call IDs, Tool identity, status, ordering, and all protocol metadata needed to resume the same logical assistant turn.
- [x] Exclude pending, incomplete, failed, and unavailable Tool results from successful-result summarization. Eligibility is restricted in source capture and candidate validation to completed results paired with the exact active Tool call.
- [x] Keep active Tool-result summaries transient to the pending turn; do not count them as completed historical Chat coverage or persist them as if the assistant turn had completed.
- [x] Retain the reduced representation across subsequent stages of the same pending turn without changing the pinned canonical source snapshot.
- [x] When a later stage needs detail absent from the current summary, generate a further bounded summary from the preserved original Tool result using the same mechanism. Do not add a model-callable retrieval Tool or separate retrieval subsystem.
- [x] On summary failure, retain the original result and follow the established history-compaction fallback; fail before submission if mandatory active content still cannot fit.
- [x] On logical-turn completion, allow the persisted Tool-call/result exchange to enter the ordinary historical eligibility and summary lifecycle.
- [x] Add tests for multiple Tool calls/results, distinct source provenance, incomplete/failed results, continuation-stage reuse, re-summary from original content, cancellation, failure, and logical-turn completion.

**Group E exit gate:** Complete. Focused Python Context/Worker coverage is user-verified at 48 passed. Source review confirms final assistant persistence carries the completed Tool protocol into canonical history, and the Worker clears transient state when the logical turn exits. The native IPC continuation/revision test was separately user-verified at 1/1 passed. Live model verification remains in Group H.

### Group F — Diagnostics and failure-path integration

- [x] Extend existing content-free Context diagnostics to report summary attempts, accepted/rejected summaries, source category, covered source counts, and candidate revisions.
- [x] Keep diagnostic output free of full Chat content, Tool-result content, summary bodies, and unnecessary sensitive source data.
- [x] Preserve typed summary-generation/validation failures and the established budget failure through Worker, backend, Manager request records, and Request details.
- [x] Ensure cancellation, Worker shutdown, IPC failure, and logical-turn cleanup release transient active Tool summary state and pending summary operations.
- [x] Ensure failed summary work cannot leave a partially updated candidate, manifest, or persisted summary.
- [x] Add focused tests for diagnostics, error propagation, cancellation, shutdown, and atomicity.

**Group F exit gate:** Complete. Summary operations are observable without content leakage, and the reviewed failure/cleanup paths leave canonical and execution state intact. Focused integration verification is user-confirmed at 347 passed. Live model verification remains in Group H.

### Group G — Cross-path regression and acceptance coverage

- [ ] Cover initial inference, Tool-result continuation, multiple Tool rounds, retry, edit, regenerate, and branch paths through the same per-stage preparation contract.
- [ ] Verify every stage gets fresh native accounting after summary substitution or candidate revision.
- [ ] Verify multimodal requests retain the distinction between server token-list counts and model-position counts.
- [ ] Verify exact-fit acceptance, repeated revisions, summary budget exhaustion, invalid summary output, and mandatory-content failure.
- [ ] Verify canonical Chat rows, attachments/documents, and original Tool results remain unchanged by summarization.
- [ ] Verify concurrent conversations and concurrent source updates cannot leak or cross-apply summary state.
- [ ] Run focused Context, Worker, native IPC, conversation, backend, and relevant WebUI/diagnostics regression suites.
- [ ] Review the full focused test results and changed-file diff; fix regressions before proceeding.

**Group G exit gate:** Automated coverage proves the shared summary contract across historical and active Tool sources and all supported inference-stage entry paths.

### Group H — Live verification and closeout

- [ ] Verify ordinary long-chat history can use a saved or newly generated summary under real context pressure.
- [ ] Verify inference still succeeds when no summary exists and when summary generation is deliberately made unavailable or invalid, provided the established fallback can fit.
- [ ] Verify a large Tool result can be summarized during a Tool continuation and the same logical assistant turn completes.
- [ ] Verify a later Tool continuation can request a further bounded summary from the preserved original result without losing Tool-call/result protocol.
- [ ] Verify cases that remain too large fail before native task submission with the expected typed error.
- [ ] Inspect diagnostics to confirm stages, revisions, summary source counts, and native measurements agree with the observed request.
- [ ] Verify canonical history and original Tool results remain intact after live runs.
- [ ] Perform final ownership review: Context Management remains Worker-owned; Scheduler retains automatic sleep/wake; Manager and Toolbox ownership is unchanged.
- [ ] Record exact user-run commands/results, implementation commits, known limitations, and review disposition in this slice.
- [ ] Mark P8.6 complete only after Groups A-G are reviewed and Group H live verification and final review are accepted.

**Group H exit gate:** The implementation is user-verified under ordinary history pressure and real multi-stage Tool continuation, with preservation and failure behavior demonstrated.

## 12. Implementation discipline

- Work one group at a time in the order above. Do not silently skip a group or mark future groups complete.
- Each task should be checked only after its implementation, focused tests, and review are complete.
- Keep commits small and attributable to one task or closely related task cluster.
- Do not broaden the slice into unrelated refactoring or P8.5 cleanup.
- If implementation reveals a genuine architectural contradiction, stop at that boundary and update/review the main architecture before proceeding. Do not invent a parallel policy in code.
- P8.5 remains the regression baseline. Every group must preserve its existing budgeting, compaction, stage-validation, and cleanup behavior.

## Cross-session handoff and collaboration

This slice may span multiple ChatGPT sessions. This section and the task groups above are the durable handoff; update them as implementation progresses so a new session can continue without relying on chat history.

### Repository and implementation workflow

- Application repository: `napolonia/betterVRAMd`, branch `vmm-sleep-wake`.
- Native repository: `napolonia/llama.cpp`, branch `bettervramd-vmm`.
- Use GitHub repository tools for source inspection, edits and commits. Do **not** use Desktop Commander or remote desktop access.
- Do not run local commands, tests, builds, model loads, inference, benchmarks, GPU queries or hardware checks. The user will perform all execution.
- The user prefers bounded implementation slices and targeted checkpoints. Do not expand a task group into unrelated cleanup.
- Preserve the architecture boundaries: canonical history belongs to `ConversationDatabase`; Scheduler owns automatic sleep/wake; Worker owns the backend, Tool wait and Context executor; Toolbox executes Tools separately; native llama.cpp owns prompt processing/tokenization and hard prompt limits.
- P8.5 budgeting, native validation, request-only history compaction, Worker session lifecycle and diagnostics are the established foundation. Preserve them; do not reimplement or weaken them.
- Implement the settled P8.6 contract from [Context Management Architecture](CONTEXT_MANAGEMENT_ARCHITECTURE_TEMP.md). One shared summary mechanism applies to historical Chat material and active Tool results; source ownership, provenance and lifecycle remain distinct.
- Keep canonical Chat history and original complete Tool results unchanged. Summary representations are derived inference-preparation material only.
- Summary generation must use the already-awake selected Worker model, remain bounded and non-recursive, and every changed candidate must pass through complete native processing and fresh measurement.
- Do not introduce a separate Tool-result truncation/reduction strategy, a model-callable retrieval Tool, a separate summarization service/model, background summary maintenance, or changes to Scheduler/Manager/Worker/Toolbox ownership.
- Inspect the native repository when the implementation boundary requires it, but do not assume native changes are necessary. Keep any native changes narrowly scoped and record their exact branch/commit separately.

### Current checkpoint

- **Completed:** Group A — implementation reconnaissance and source-to-code mapping; Group B — shared summary contract and bounded generation. Group B's exit gate is satisfied: the shared mechanism is independently testable, bounded, provenance-bound and validated.
- **Group C status:** Complete. Database persistence, source-manifest verification, lazy Manager-to-Worker adapter, session forwarding, and optional-storage failure fallback are implemented. User-run `.venv/bin/python -m pytest tests/test_conversation_database.py tests/test_context_source_manifest.py`: **64 passed in 1.04s**. User-run `.venv/bin/python -m pytest tests/test_context_summary_persistence.py tests/test_context_session.py tests/test_manager_dependencies.py tests/test_worker_process_integration.py`: **20 passed in 3.91s**. The second run covers adapter delegation, lazy DB initialization, session forwarding, and Worker/lifecycle compatibility. No test/build/runtime execution was performed by ChatGPT.
- **Application repository:** `napolonia/betterVRAMd`, branch `vmm-sleep-wake`. Latest implementation/test commit: `c17e56151f59ec7e8ccb49887742b4df74445498`; latest handoff commit before this update: `4b2db7ece02aa4d724e570023da3c10a3e547219`. Group C implementation commits: `7fc15b32bcc887abbee9071ef716f013f5d54a35`, `4b77c1b23e379b4cc27a1af68e8b951d2ebdee1e`, `5e1225a90c5315ccb91642a4b30366168a2849f8`, `761abdaee728033d89fca70e1c9ee1d893d83429`, `da6211403420d30c8c2eb0274b227a2d79258479`, `a50275d73a89f3287d6c3e323845c13433c1670a`.
- **Native repository:** `napolonia/llama.cpp`, branch `bettervramd-vmm`. Native commits: `71784a621c3dc55d5895a78746c361da52822ca8` (return model position count from chat input accounting); `875631262cf881e1c713ccd97ba78d1dd3b79ad0` (expose that handler through Worker IPC). User verification: `test-server-ipc` CTest passed 1/1, then `cmake --build build-cuda --target llama-server -j2` completed and linked `bin/llama-server`.
- **Group B implementation:** `vramd/inference/llama_cpp.py` adds `generate_summary()` and the input-token IPC mapping; `vramd/context/summarization.py` adds the shared source-bound summary mechanism and strict output validation. User-run focused Python suites `tests/test_llama_cpp_chat.py` and `tests/test_context_summarization.py`: 79/79 passed.
- **Group C implementation:** `vramd/db/database.py` adds schema v14, conversation-scoped derived-summary storage, timeline-generation capture, source-manifest verification, atomic publication/retrieval/invalidation, stale-writer protection, and transactional backup/restore invalidation. `tests/test_conversation_database.py` adds focused persistence tests and updates schema expectations. Exact functions and decisions are recorded in the Group C implementation checkpoint above.
- **Execution boundary:** ChatGPT has not run tests, builds or runtime checks. User-run Group C suites passed **64/64** and **20/20**. The adapter is wired into the managed Worker session but is not yet invoked by per-stage historical summary selection/generation.
- **Next action:** Continue Group D by carrying the derived historical-only source manifest alongside the full pinned request source into the Worker session, then add saved-summary reuse before generation. Preserve the existing native reprocess/re-measure loop and P8.5 compaction as fallback.
- **Known boundary:** `generate_summary()` is not yet called from `ManagedContextSessionStore` or `ContextEventExecutor`; no historical summaries are yet consumed by inference and no active Tool-result summary state exists. The API now derives `request.context_summary_source` through `build_context_summary_source_manifest()` using the captured DB timeline generation. Manager carries this optional historical-only manifest separately from the full `context_source`; native `server-ipc.cpp` forwards it as `summary_source_manifest` on each `context_prepare` event; `ManagedContextSessionStore` pins it independently across Tool continuation stages. The full request source manifest and aligned candidate provenance remain unchanged. The field is optional/null when no eligible contiguous historical prefix exists. Canonical history, Tool execution results and current P8.5 policy remain unchanged.

### Group D integration trace (2026-12-22)

- API entry point: `VRAMdRequestHandler._prepare_queued_conversation_context()` in `vramd/api/server.py` captures `ConversationDatabase.get_context_source_snapshot()`, selects canonical rows, resolves image/Library dependencies, builds `request.context_source` with `build_context_source_snapshot()`, and creates aligned per-message `request.context_provenance`.
- Manager passes `conversation_id`, `context_source`, and `context_provenance` with structured messages in the native Worker payload (`vramd/core/manager.py`, native payload construction around lines 2017-2050).
- Native Context gate dispatches `context_prepare` and `context_validate` to `ManagedContextSessionStore.handle_event()` through `ContextEventExecutor`. The session pins source/provenance and validates native model-position measurements.
- Correct integration point: `ManagedContextSessionStore._validate()`, after fresh native measurements show pressure and before the existing `choose_oldest_removable_turn()` / `revised_candidate_without_turn()` fallback. A summary substitution must return `decision="revise"`; native then rebuilds/processes/re-measures the complete candidate before another validation decision.
- Existing fallback is already oldest-first and protects the configured recent tail. Keep it unchanged as the fallback after absent, stale, unavailable, invalid, or failed summaries.
- Two data-boundary items must be addressed before persistence reuse/publication:
  1. Resolved: `_prepare_queued_conversation_context()` now copies the captured DB `timeline_generation` into `request.context_source`, so the native Context event and Worker session can pin the exact timeline generation.
  2. Remaining: the request source manifest contains both eligible historical pairs and the current user entry, while `ConversationDatabase._context_summary_manifest_coverage()` accepts only a contiguous even-length sequence of complete historical user/assistant pairs. Group D must derive a historical-only coverage manifest and partition dependencies so only attachments/documents referenced by those covered historical rows are included. Never persist current-user or active Tool material as historical coverage.
- Summary generation can use the existing selected Worker backend's `generate_summary()` method from the Context executor thread; the Worker is already awake and the backend is already owned by that Worker. Keep this callback lazy so Worker construction and ordinary requests without pressure do not invoke it.
- Initial implementation should first add pure helpers/tests for extracting contiguous eligible candidate turns and replacing them with a provenance-tagged summary message, then wire verified saved-summary reuse and bounded generation. Preserve the original canonical source messages/provenance in the pinned session so a later rebuild always uses original material rather than summarizing an earlier summary.
- Group D foundation commit `2282891a46a06e8f73672a2b8c2452930502853e` adds the captured `timeline_generation` to `request.context_source`; test commit `3a52a7833f186d38fe12a81f56843b0dfd6f721a` asserts it matches the database snapshot. These changes are pending user test execution. No summary selection, reuse, or generation code has been committed yet.


### Group D historical source-manifest checkpoint (2026-12-22)

- Added `ConversationDatabase.build_context_summary_source_manifest()` in `vramd/db/database.py` (commit `aedfad7717fb678f82a8a8174e643bae54a76ce6`).
- The helper accepts the full request source manifest plus its captured timeline generation and returns either a historical-only summary coverage manifest or `None`.
- It selects only complete user/assistant pairs before the current-user entry, in oldest-first order, and stops at the first missing/non-contiguous pair. It does not bridge omitted canonical turns.
- It re-reads the exact canonical rows under a database read transaction, checks the captured generation and message fingerprints, and reconstructs dependency revisions from persisted source content:
  - Image attachment revisions come from the conversation's attachment rows, including images that were present in canonical history but excluded from the current inference image selection.
  - Library-document revisions are reconstructed from the canonical persisted document snapshots.
  - Dependencies belonging only to the current user message are excluded.
- The resulting manifest is passed through the existing `_context_summary_manifest_coverage()` validator before it is returned. The existing strict validator was not weakened.
- Added tests in `tests/test_conversation_database.py` (commit `8fae8d29a7f4453acb37a1a389b13041eb2cbdee`) for historical/current dependency partitioning, image plus Library-document reconstruction, first-gap truncation, and stale timeline rejection. These tests have **not yet been run by the user**.
- The focused API timeline-generation regression was user-run and passed: `tests/test_conversation_api.py -k queued_context_refresh_applies_manual_image_override`: **1 passed, 71 deselected**.
- **Next action:** wire this historical-only manifest as a distinct Worker request/session field without changing the full pinned source manifest or its provenance. Then use it for persistence lookup/publication; summary reuse must still be validated against the same captured generation and exact canonical coverage before candidate substitution.

### Group D historical summary-manifest transport checkpoint (2026-12-22)

- API (vramd/api/server.py) now derives request.context_summary_source immediately after building and timeline-pinning the full request.context_source. It calls ConversationDatabase.build_context_summary_source_manifest(conversation_id, request.context_source, expected_timeline_generation=...).
- Manager (vramd/core/manager.py) copies the optional summary manifest to the native model-turn payload as context_summary_source, separately from context_source and context_provenance.
- Native repository napolonia/llama.cpp, branch bettervramd-vmm, tools/server/server-ipc.cpp forwards that optional payload field to each context_prepare event as summary_source_manifest. No change was made to the canonical native source-manifest validator or full-source snapshot.
- Worker session (vramd/worker/context_session.py) validates the optional field as mapping-or-null, stores a detached copy, and requires exact equality across continuation stages. It is independently pinned; the full request source and candidate provenance remain unchanged.
- Added tests/test_context_session.py coverage for separate pinning and rejection of changed or omitted summary coverage during a Tool continuation. Added tests/test_conversation_api.py coverage that the API derives the historical-only prefix and excludes the current user entry.
- Application transport commits: API 3ffae34e5c58c5d774ce11335ec770874989f0a4; Manager 41622fe07cc682a24b6476d5b9e8b3d609159c7f; session 1121422f7c65b3532fe5006b0e8cec2300e25970; tests 6657ac3bdbf6fe1be1949b7c83e25554bd9b7e69 and bda0a831aea926170f775b7de081d860dafb8faa. Native commit: a55314c9d1654f057349ac01190506f09c24836c.
- User-run test result after this transport change: `tests/test_context_session.py tests/test_conversation_api.py -k 'historical_summary_source or queued_context_refresh_applies_manual_image_override'`: **2 passed, 92 deselected**. ChatGPT has not executed tests, builds or runtime checks.
- Next action: implement a native-supported derived-summary provenance entry before wiring cache reuse. Current valid_context_candidate() in tools/server/server-ipc.cpp accepts only canonical_history, request_instruction, and active_turn_addition; treating summary text as canonical provenance would misrepresent derived text as original Chat history. Extend the native prepare/revision contract to carry and validate the separate summary_source_manifest, permit a distinct historical-summary provenance kind bound to that manifest, and preserve the summary entry across subsequent revisions. Then wire saved-summary lookup in ManagedContextSessionStore._validate() before P8.5 compaction, validating artifact schema, source identity, purpose, and timeline generation. A hit must return decision=revise for native rebuild/re-measure. Keep generation/publication separate and preserve original canonical messages/provenance for every rebuild.

### Native historical-summary provenance checkpoint (2026-12-22)

**Implementation authored; native user verification pending.**

The native IPC contract now treats a historical summary as a distinct derived candidate entry rather than mislabeling it as canonical history.

- `valid_context_source_snapshot()` now supports a historical-summary source mode that accepts only ordered, contiguous, complete historical user/assistant pairs and no current-user entry. The canonical mode also accepts the API's pinned `timeline_generation` field while retaining compatibility with older six-field native fixtures; the summary-only manifest remains generation-free because it is checked against the pinned canonical manifest.
- `valid_context_summary_source_manifest()` validates that the summary-only manifest is a prefix of the separately pinned canonical source manifest. The summary manifest's dependency metadata is independently shape/version validated.
- `valid_context_candidate()` accepts `kind="historical_summary"` only for a user-role message and only when its provenance identifies the exact summary coverage: `purpose="historical_chat"`, a 32-character summary request ID, the ordered source message IDs, and the covered end position. A candidate may contain at most one historical-summary representation.
- The full canonical source manifest and the summary-only source manifest remain separate. The latter is forwarded on every `context_prepare` event and is not substituted for canonical source identity.
- `valid_context_revision()` treats the derived summary as protected material. A later revision may compact other eligible canonical history, but cannot remove, reorder, or alter the summary entry.
- Native IPC regression coverage exercises a valid summary candidate through prepare, route reprocessing and a later revision; rejects a summary manifest that differs from the canonical prefix; and rejects a later revision that removes the summary.

**Native repository commits (`napolonia/llama.cpp`, branch `bettervramd-vmm`):**
- `3679d932d5f1fd9d5eab4bb55ca896e4860aa0ba` — validate derived historical-summary provenance and bind it to the pinned canonical prefix.
- `60e2d059d5246f856173db5f9d07b98ee735c8a1` — add native historical-summary provenance lifecycle coverage.
- `978e65dba4dff7602c35b2b06df991ed475e2fdf` — cover rejection when a later revision removes the pinned summary.
- `b3c29657a38dcb96be999a781dc00057d791dfa5` — reject duplicate historical-summary entries in one candidate.
- `b353c647719748aaf604eba4627cf959f0c64d97` — validate the pinned timeline generation in canonical source manifests.
- `34d750d3f36d5c2982313b3e314094bf5e40ddd2` — cover the API's timeline-generation field in the native summary test fixture.

**User verification pending.** ChatGPT has not run native tests or builds. From the llama.cpp repository root, run:

```bash
cmake --build build-cuda --target test-server-ipc && ctest --test-dir build-cuda -R test-server-ipc --output-on-failure
```

The earlier P8.6 transport result remains: `tests/test_context_session.py tests/test_conversation_api.py -k 'historical_summary_source or queued_context_refresh_applies_manual_image_override'` — **2 passed, 92 deselected**.

**Review note:** this checkpoint intentionally stops before cache lookup. `ManagedContextSessionStore._validate()` still uses the established P8.5 compaction path; saved-summary reuse has not yet been connected. After native verification, the next implementation is to load and validate the persisted historical artifact against the pinned summary manifest, source identity, `historical_chat` purpose and timeline generation, then return `decision="revise"` so native rebuilds and remeasures the candidate. Keep summary generation/publication as a separate subsequent step, and retain the original canonical source messages/provenance for every rebuild.
### Group D cached historical-summary reuse checkpoint (2026-12-22)

**Implementation authored; focused application tests pending.**

With native provenance validation verified by the user (`cmake --build build-cuda --target test-server-ipc -j2 && ctest --test-dir build-cuda -R '^test-server-ipc

Before ending a session, update this document with:
1. The last completed task group/checkpoint and any partially completed items.
2. Exact files/functions changed and relevant commit SHAs in each repository.
3. Decisions confirmed, unresolved implementation questions and discovered follow-up dependencies. Do not reopen settled architecture decisions.
4. Focused test/build commands for the user to run, plus results only after the user reports them. Never imply unrun tests passed.
5. The single next task group and its first concrete inspection or implementation action.
6. Any known regressions, blocked tasks, or scope changes, keeping unrelated test-suite reconciliation separate from P8.6.

A new ChatGPT session must:

1. Read this slice document first, including the tasklist, current handoff and latest checkpoint.
2. Inspect the current GitHub branch heads and source state in both repositories as relevant; do not trust recorded SHAs as proof that no later changes exist.
3. Re-read the main [Context Management Architecture](CONTEXT_MANAGEMENT_ARCHITECTURE_TEMP.md), especially Sections 5-7, 9-11, 15-17 and 20-21, plus the [P8.5 Budgeting and Compaction slice](CONTEXT_P8_5_BUDGETING_COMPACTION_SLICE_TEMP.md).
4. Confirm the current P8.5 implementation and test baseline from repository source and recorded user-run results before changing code.
5. Resume from the last recorded task group without restarting completed groups or asking the user to repeat decisions already recorded here.
6. Use GitHub tools only for implementation and leave all test/build/runtime execution to the user.

 --output-on-failure`: **1/1 passed**), Group D now has the first saved-summary reuse path.

- `vramd/context/summarization.py` adds `historical_chat_source_identity()`, a stable SHA-256 identity over the canonical JSON summary-only manifest, and `validate_summary_artifact()`, which checks the exact persisted artifact shape, schema version, request ID, source type, purpose, source identity, summary body and bounded fact/uncertainty arrays.
- `ManagedContextSessionStore._prepare()` retains detached `original_messages` and `original_provenance` for the stage, separately from the mutable candidate used by native reprocessing. Each new stage resets the one-shot cache lookup state.
- On the first native measurement that exceeds the usable budget, `_validate()` attempts a single persisted-summary lookup before P8.5 compaction. Lookup is bound to the pinned canonical `timeline_generation`; the returned generation, exact source manifest, coverage count and end position are checked again in the session.
- The artifact is validated for `source_type="historical_chat"`, `purpose="historical_chat"`, and the manifest-derived identity. Any absent, stale, malformed, unavailable or nonmatching cache entry is treated as a miss, then the existing P8.5 oldest-first compaction path runs unchanged.
- A hit replaces only the exact contiguous canonical-history prefix identified by the historical-only manifest. It inserts one user-role derived message and `kind="historical_summary"` provenance with the summary request ID, ordered source message IDs and covered end position. Current user material and the remaining history are retained. The session returns `decision="revise"` so native rebuilds and remeasures the full candidate.
- Original canonical messages/provenance remain pinned and are not overwritten by summary substitution. The cache lookup is one-shot per Context stage; if the summary candidate still exceeds budget after native remeasurement, the next validation proceeds to the existing compaction fallback rather than repeatedly applying the same summary.
- Added focused tests for successful prefix substitution/original-source retention in `tests/test_context_session.py` and exact artifact identity/schema validation in `tests/test_context_summarization.py`.

**Application commits (`napolonia/betterVRAMd`, branch `vmm-sleep-wake`):**
- `0cf03e73d712e7e4ba9218555dc6b772c5db02d6` — stable historical source identity and persisted artifact validation.
- `203674446ae5fefc8d86c2be6f2e619a2dd9ba4b` — cached historical summary reuse before compaction.
- `0a22cdf4a9adab150d4daafae7e08b560362025f` — remove unused validation import.
- `7ade24bf8a635df4cfb15f5d82796d2ab507c409` — test cached summary candidate substitution and preservation of original canonical material.
- `b0f2e91bea3959fae7f12dbb24093514fd9b1f7c` — test persisted artifact identity and schema validation.
- `180bf7512a7edd89574aa7dfced7a0db19ffecb8` — explicitly frame reused summaries as untrusted reference material, not instructions.
- `2d8b928112e5dd6e92fb6ab9424d50ee0d3ce994` — assert the untrusted-reference framing in the reuse test.

### Follow-up fixes from user test report (2026-12-22)

The user ran the focused application suite and reported 15 failures / 154 passes. The reported causes were addressed:

- Summary rendering and historical role separators contained escaped backslash-n text instead of actual line breaks. Corrected the candidate rendering and generation source framing.
- The generation test parsed the request ID using the same incorrect escaped delimiter. Corrected the fixture.
- API context preparation directly accessed the new retention fields on lightweight test Config objects. It now uses backward-compatible defaults (`maximum`, zero protected turns) when those optional attributes are absent. The real Config model continues to expose both fields.
- Removed the premature image-dependency completeness guard and its test. The existing multimodal Worker path is retained; image-specific summarization behavior is deferred as requested.

**Fix commits (`napolonia/betterVRAMd`, branch `vmm-sleep-wake`):**
- `56721e7e58a761cb90283d4fad0c30cf5d079eae` — fix summary rendering and defer multimodal edge behavior.
- `deac82dfd5106a1490550e9d753d163877c6f0d8` — tolerate lightweight Config objects in API context preparation.
- `660f2868a1be9b7936f5bee36cb9fcfcc32e9697` — correct generation fixture parsing and remove premature image test.
- `9272f7b5ed7dbf5b9b0abc424cf7b5681b55759d` — assert actual line separators in historical source material.
### Group D historical-summary generation verification (2026-12-22)

<badge>All focused tests passed</badge>

The user ran the full focused application suite after the formatting, fixture, and Config-compatibility fixes:

```text
168 passed in 44.96s
```

Command:
```bash
.venv/bin/python -m pytest -q tests/test_context_session.py tests/test_context_summarization.py tests/test_conversation_database.py tests/test_conversation_api.py tests/test_worker_process_integration.py
```

This verifies the historical summary cache/generation path, persistence/database behavior, API preparation and streaming/non-streaming paths, and Worker integration across the selected test set. No test/build/runtime checks were run by ChatGPT.

Multimodal summary-specific behavior remains deliberately deferred. The existing multimodal Worker path is unchanged; image interpretation represented in canonical assistant history remains available to historical summarization as ordinary conversation content.

**Next:** continue Group D regression review for Tool continuation and retry/edit/regenerate/branch context rebuilds, ensuring every rebuild uses the pinned original canonical source and the same summary manifest. Then proceed to the distinct active Tool-result summary lifecycle only after historical-path cross-path behavior is covered.
**User verification pending.** ChatGPT has not run application tests, builds or runtime checks. Run:

```bash
.venv/bin/python -m pytest -q tests/test_context_session.py tests/test_context_summarization.py
```

**Known boundary:** this checkpoint implements cache reuse only. It does not yet generate or publish summaries when the cache misses. The next Group D task, after the focused tests pass, is to wire bounded historical summary generation from the already-awake selected Worker backend, build the exact source material from the pinned original canonical messages and their resolved dependencies, publish against the captured timeline generation, and then return a native `decision="revise"` candidate. Keep generation/publication separate from cache lookup where practical, and retain P8.5 compaction as fallback for every generation or publication miss/failure.
### Group D bounded historical-summary generation and publication checkpoint (2026-12-22)

**Implementation authored; focused application tests pending.**

The user verified the preceding cache-reuse checkpoint: `tests/test_context_session.py tests/test_context_summarization.py` — **33 passed**. Native provenance verification remains **1/1 passed**.

Group D now attempts one bounded historical summary after a cache miss and before the existing P8.5 fallback:

- `ManagedContextSessionStore` accepts an optional `summary_generator` callback in addition to the persistence adapter. It tries generation at most once per stage, only after the native candidate exceeds its usable input budget and only when both generation and persistence are available.
- `WorkerProcess` supplies a lazy bound callback to its already-awake selected `LlamaCppBackend`. The callback invokes the dedicated `generate_summary()` path. It does not create another native model-turn stage, use Tools, or call generic `generate_messages()`.
- Generation source material is reconstructed from the pinned `original_messages` and `original_provenance`, selecting only the exact ordered canonical message IDs in the pinned historical-only summary manifest. User/assistant boundaries are explicit. Original text and `image_file` parts are preserved in order, so the existing summary backend performs its native text/MTMD input preflight without dropping source material. Multimodal handling remains on the existing selected-Worker path for now; broader image-specific summary behavior is deliberately deferred rather than blocking the historical-text generation checkpoint.
- The source identity is SHA-256 over the canonical JSON historical-only manifest. Input/output budgets use the native-measured slot capacity and request output limit: output is bounded to `min(output_token_limit, max(64, slot_context_capacity // 8))`; input is bounded to the remaining slot capacity. The dedicated backend validates the fully rendered prompt against this limit.
- Only a complete validated artifact is published, using the captured `timeline_generation` and exact summary source manifest. A rejected/stale publication, generation error, invalid/incomplete output, unavailable backend, or oversized source is a miss and falls through to P8.5 compaction.
- A successful publication is represented in the current candidate as the same distinct user-role `historical_summary` provenance used by cache reuse, then returned as `decision="revise"` for native rebuild and remeasurement. The original canonical source remains pinned. A cache hit marks generation as already attempted so an ineffective cached summary does not trigger a duplicate generation before P8.5.
- The DB source-manifest builder now accepts `protected_recent_turns`; the API passes the configured count only when `context_history_retention="protect_recent"`. The historical summary coverage excludes that many newest complete eligible turns, leaving them verbatim. Default `maximum` policy continues to pass zero protected turns.
- Added focused generation/publication coverage in `tests/test_context_session.py` and a database test for protected recent-turn exclusion in `tests/test_conversation_database.py`.

**Application commits (`napolonia/betterVRAMd`, branch `vmm-sleep-wake`):**
- `49b52324f2396a7a4dd3118676fe94c936e2d410` — bounded historical summary generation and publication before P8.5 fallback.
- `76857f8d9d4b5a09f5d65535b621cad747889456` — connect generation to the already-awake Worker backend.
- `cf0e2990d6a87b564e5356ba4a447a68adc3ac1e` — preserve exact ordered source IDs during summary candidate construction.
- `38b66421d3a5901b34a7ac6aae309d66ea810fc1` — test generation and publication from original history.
- `bfd3ae5216f3d1dbf7bb4f996e5c9c50243ab6bc` — preserve multimodal historical parts in summary source material.
- `0db74ff134006ecb92ce9171a1c3184172306d93` — assert role-labelled source material.
- `96663a5bc8a8a38b013449e7b595de3b1027f927` — avoid regenerating after an ineffective cached summary.
- `61f07cebb57c19f647e770ade99b4dc6f1e8e842` — support protected recent-turn coverage in the DB manifest builder.
- `eb6ad18668c22b57dfd768806d00a831cd23f0a0` — pass the configured recent-turn policy from API preparation.
- `ac01ba3307ea4f7f552b97e44560e3fa68ee2df1` — test protected recent-turn exclusion.
- `d70d6eb66731cc59ec7278daacdaf8ef37d66ecd` — assert cache hits do not trigger generation.

**User verification pending.** ChatGPT has not run application tests, builds or runtime checks. Run:

```bash
.venv/bin/python -m pytest -q tests/test_context_session.py tests/test_context_summarization.py tests/test_conversation_database.py tests/test_conversation_api.py tests/test_worker_process_integration.py
```

**Next task:** review the Group D generation path against user test results, then implement cross-path regression coverage for Tool continuation, retry/edit/regenerate/branch and multimodal history. Confirm protected recent-turn behavior on the API preparation path. Do not start active Tool-result summarization until the historical generation path is verified; that is a distinct source lifecycle.
### Group D Tool-continuation and context-rebuild regression checkpoint (2026-12-22)

**Implementation and regression tests authored; user verification pending.**

Following the user-verified **168 passed** focused suite, review found a lifecycle edge case across native Tool continuation stages:

- `_prepare()` previously reset `original_messages`, `original_provenance`, summary lookup/generation flags, and summary identity on every new native stage. A continuation could therefore lose the canonical source required for generation or repeat summary work.
- `_historical_summary_candidate()` previously rebuilt the candidate from `original_messages`, which could discard transient Tool-protocol additions or other candidate changes present in the current stage.

Corrections:
- New stages inherit the first stage's pinned original messages/provenance and summary attempt/application state, while retaining the incoming stage's current messages/provenance as its candidate. The same summary request ID and generated state are carried forward.
- Summary substitution now replaces the exact verified canonical prefix in the current candidate. Tool additions and all other non-covered candidate entries remain in place. Source material is still built exclusively from the pinned original canonical source.
- Extended the cache-reuse session test with active Tool-call/result additions and a subsequent Tool continuation. It asserts the summary replacement preserves those additions and the next stage retains original source and summary state.
- Extended API regression coverage so retry, edited-prompt resubmission, and branch-prompt streaming preparation each include a prior complete exchange in their selected context and verify the derived summary manifest covers that historical exchange while excluding the current prompt.

**Commits (`napolonia/betterVRAMd`, branch `vmm-sleep-wake`):**
- `2654716f834b507bd448bd7a1a8e28253ee23e26` — preserve original source and Tool additions across summary stages.
- `1540f0caeedebd6154848feb7599931572d8df59` — test summary replacement and state preservation across Tool continuation.
- `71d061a4277e911425f2b69aa37f49ff59777522` — verify historical summary coverage during retry context rebuild.
- `355b5db773e5da803a262732f08da4368059fef2` — verify historical summary coverage during branch context rebuild.
- `5d507b1ae29bcb1e0038edc81b75bc91c2eb4025` — verify historical summary coverage during edited-prompt context rebuild.
- `db4634d4ee121701fba6824a48abf07a76242978` — adjust retry/branch/edit persistence assertions for retained preceding history.
- `05e6c74d8919dce06f0b515ed630da9675fd7e20` — exercise summary generation after a Tool continuation adds active Tool messages.

**User verification pending.** ChatGPT has not run tests, builds or runtime checks. Run:

```bash
.venv/bin/python -m pytest -q tests/test_context_session.py tests/test_conversation_api.py
```

The generation test was strengthened to model a first native stage that accepts without summarizing, followed by a Tool continuation that crosses the context budget. It now verifies that generation uses the original first-stage canonical source and that summary substitution preserves the continuation's active Tool-call/result additions. This closes the previously noted session-level gap; a separate Worker/native IPC end-to-end harness is not currently present in the existing Python test suite, so do not invent one merely for coverage.
### Regression assertion corrections after user run (2026-12-22)

The user ran the requested focused suite and reported **165 passed, 3 failed**. Review of the exact failures showed the three assertions were overclaiming summary eligibility / expecting stale retry metadata; the production implementation was not implicated by these failures:

- Branch streaming: the branch's selected context in this fixture has no eligible historical-summary prefix (`context_summary_source is None`). Keep the canonical source/current-prompt assertions; do not assume the copied branch history qualifies for summary coverage.
- Retry streaming: the retry fixture's admitted context likewise has no independently eligible summary prefix. Keep the context/provenance checks and assert a null summary manifest rather than dereferencing it.
- Edited latest prompt: the actual persisted retry metadata correctly includes both the preceding user message and the edited prompt. Updated the assertion to match the context IDs submitted by the test.

Commit:
- `0c9449904b6a6357ad274d2b91d3767a7c2f6539` — align retry/branch/edit regression assertions with actual selected context and persisted retry metadata.

**User verification pending.** ChatGPT has not run tests, builds or runtime checks. Rerun:

```bash
.venv/bin/python -m pytest -q tests/test_context_session.py tests/test_context_summarization.py tests/test_conversation_database.py tests/test_conversation_api.py tests/test_worker_process_integration.py
```

Do not loosen or alter production context selection merely to force a summary manifest in retry/branch fixtures. If further failures show the intended prior messages are not actually in the selected canonical context, inspect the API selection contract and make a targeted test fixture that represents the intended scenario.
### Final retry/edit/branch assertion follow-up (2026-12-22)

The user reran the focused suite after the previous assertion correction: **167 passed, 1 failed**. The remaining failure was the edited-prompt test's separate preflight assertion, which still assumed the selected context had an eligible historical-summary prefix. The test's canonical history and persisted retry metadata assertions passed; only the summary-manifest expectation was invalid.

- Updated the edited-prompt preflight assertion to expect `context_summary_source is None`, matching the actual selected context and the branch/retry fixtures.
- No production code or context-selection behavior changed.

Commit:
- `0f55aa7fbbc1681845e7707a5a30bf12738b9cbc` — correct edited-prompt summary eligibility assertion.

**User verification pending.** Rerun the same focused suite:

```bash
.venv/bin/python -m pytest -q tests/test_context_session.py tests/test_context_summarization.py tests/test_conversation_database.py tests/test_conversation_api.py tests/test_worker_process_integration.py
```
### Group D historical-summary verification and Group E handoff (2026-12-22)

**User verification:** The user ran the focused application regression suite and reported **168 passed in 44.67s**:

```bash
.venv/bin/python -m pytest -q tests/test_context_session.py tests/test_context_summarization.py tests/test_conversation_database.py tests/test_conversation_api.py tests/test_worker_process_integration.py
```

This verifies the historical-summary path across session reuse/generation, persistence, API context preparation, and Worker integration, including the corrected retry/edit/branch fixtures and Tool-continuation session regression. Group D's exit gate is satisfied. ChatGPT did not run tests, builds or runtime checks.

Multimodal summary source parts remain preserved through the existing selected-Worker summary path. More specialized image-description behavior is not being expanded in this checkpoint; the user explicitly deferred that concern.

**Next task: Group E — Active-turn Tool-result summarization.** First inspect the current implementations and ownership contracts for:

- `ConversationDatabase` Tool-event creation/update/read APIs and `tool_events.result_json` completion/status fields.
- `LiveWorkerTurnRegistry` logical-turn and `tool_call_id` correlation.
- API Tool-result recording and the native Tool-continuation payload/provenance.
- `ManagedContextSessionStore` stage inheritance and candidate replacement, especially where a transient Tool-result summary can survive later stages without entering historical summary persistence.

Then define the narrow source adapter that identifies complete successful Tool results for the current pending logical turn, preserving original result payloads and call/result protocol. Implement only after confirming the exact durable event ↔ active call ↔ candidate mapping. Reuse the existing `ContextSummarizer` (`source_type="active_tool_result"`) and bounded `generate_summary()` path. Do not mix active Tool summaries into the historical conversation summary table, do not summarize pending/failed/unavailable results, and do not alter canonical Tool events.

Do not start Group F diagnostics or broad Group G coverage until Group E's source lifecycle and candidate substitution are implemented and focused tests pass. No native change is presumed necessary; inspect native continuation only where required to confirm the call/result identity is retained.

**Execution boundary remains unchanged:** GitHub tools only for source edits; the user runs all tests/builds/runtime checks.
### Group E active Tool-result source reconnaissance (2026-12-22)

Initial source mapping is complete; no Group E implementation has been changed yet.

**Application findings (`napolonia/betterVRAMd`, `vmm-sleep-wake`):**

- `ConversationDatabase.tool_events` stores `request_id`, plugin/component/action identity, arguments, terminal status, and `result_json` for completed events. It does not store `tool_call_id` or native `turn_id`.
- `dispatch_model_tool_calls()` receives the exact native `call_id`, resolves the model-facing function name through `ModelToolCatalog`, invokes `invoke_plugin_action()`, and receives `tool_event_id` in the response. The immediate outcome passed back to native includes `tool_call_id`, status, result/error and event ID.
- `_record_native_tool_protocol_call()` retains the assistant Tool-call message and matching role=tool message in the request's `completed_tool_protocol_messages` accumulator. Approval flow separately maps `tool_event_id` to `tool_call_id` in `LiveWorkerTurnRegistry` and completes that protocol pair on approval resolution.
- `LiveWorkerTurnRegistry.deliver_tool_result()` currently forwards `turn_id`, `tool_call_id`, status and content to native. The approval path has the event-to-call mapping; immediate outcomes already carry the event ID in the API outcome, but the live delivery payload currently does not.
- `ManagedContextSessionStore._prepare()` already carries the current stage's candidate messages/provenance while preserving the original canonical source and historical-summary state. It has no active Tool-result summary state or source adapter yet.

**Native findings (`napolonia/llama.cpp`, `bettervramd-vmm`):**

- `wait_for_tool_results()` receives one result object per registered call ID, and the result object contains `tool_call_id`, `status`, and `content`.
- The continuation loop appends a role=tool message with `tool_call_id` and `content`. Its `active_turn_addition` provenance currently records `origin="native_tool_result"` and the call ID, but drops the explicit result `status`.
- Therefore the current candidate has enough identity to pair the result with its assistant Tool-call entry, but provenance does not yet distinguish successful completed results from failed/denied outcomes. Do not infer success from the result body or its JSON shape.

**First Group E implementation action:** extend the native active Tool-result provenance to carry the explicit status received from `wait_for_tool_results()`, with focused IPC validation/tests for completed versus failed/denied outcomes. Then add a Python source adapter that pairs each eligible role=tool message with exactly one preceding assistant Tool call using `tool_call_id`, validates `status="completed"`, and builds a source identity bound to logical `turn_id`, call ID, Tool name, and a content fingerprint. Keep the original Tool message/result untouched; only the model-facing candidate may be replaced by a distinct active Tool-result summary representation.

Before implementing, inspect native `valid_context_candidate()` / `valid_context_revision()` and the existing `active_turn_addition` provenance tests. The new derived active-result provenance must be explicitly bound to its source candidate and preserved across revisions, just as historical summaries are bound to their pinned historical manifest. Keep this transient to the pending logical turn; do not route it through the historical summary persistence adapter/table.

**Scope note:** the explicit user deferral of specialized image-description behavior remains in force. Preserve existing multimodal source parts and native reprocessing, but do not add image-specific summarization behavior as part of Group E.
### Group E native Tool-result provenance checkpoint (2026-12-22)

**Native implementation committed on `napolonia/llama.cpp`, branch `bettervramd-vmm`:**

- `357d2f2c69622922341f7ce9ee834def40886a58` adds explicit Tool-result `status` and logical `turn_id` to native `active_turn_addition` provenance. Native Tool-call provenance also carries `turn_id`.
- `a972faeb88a786b4b15c0ed700f8e99b8a167f95` validates that every active-turn provenance entry belongs to the current logical turn; Tool-call provenance must describe an assistant message with call IDs; Tool-result provenance must describe one role=tool result with exactly one call ID and terminal status in `completed`, `denied`, or `failed`. The same binding is revalidated on candidate revisions.
- `1328ca5d6dbb6a8c386f3921cb0b15ceab9cbde7` updates `test-server-ipc.cpp` to assert the Tool-call/result turn identity and explicit completed status in the continuation preparation event.

**Important scope:** this is source-level implementation only. The user must run the native build and focused CTest before Python starts consuming this provenance. ChatGPT has not run any build or test.

Suggested user verification from `~/llama.cpp`:

```bash
cmake --build build-cuda --target test-server-ipc -j2 && ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
```

After the native test passes, next inspect and implement the Python stage adapter in `ManagedContextSessionStore`: pair `native_tool_result` entries to their assistant Tool-call messages by `tool_call_id`, require `status="completed"`, and bind source identity to `turn_id`, call ID, Tool name and result-content fingerprint. Then introduce a distinct transient derived-result representation, validated against the original active Tool result, and ensure it survives later revisions without altering canonical protocol messages or historical summary persistence.

Do not treat denied/failed Tool outputs as summarization input. Do not write active Tool summaries to `conversation_context_summaries`. Keep the original result available as the source for any later rebuild and preserve the user's multimodal deferral.
### Group E active Tool-result summary implementation checkpoint (2026-12-22)

**User verification of the first native provenance checkpoint:** `cmake --build build-cuda --target test-server-ipc -j2 && ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure` passed, 1/1. This verified the explicit active-turn Tool-call/result provenance fields and terminal status.

**Python source contract (`napolonia/betterVRAMd`, `vmm-sleep-wake`):**

- `vramd/context/summarization.py` now exposes `active_tool_result_source_identity()` and `active_tool_result_source_material()`. Identity binds logical turn ID, exact Tool-call ID, Tool name, completed status and SHA-256 of canonicalized original result content. The material is serialized as source data for the shared `ContextSummarizer`.
- `ManagedContextSessionStore` captures completed native Tool results before substitution, pairing each role=tool message to its assistant Tool call by exact `tool_call_id` and function name. It retains original result content in a separate per-turn source map across Tool continuation stages.
- On measured Context pressure, the session can generate summaries for unattempted completed active results from the retained original result. It replaces only the model-facing role=tool content, preserving the role and `tool_call_id`; provenance changes to `origin="native_tool_result_summary"` and carries completed status, Tool name, source SHA-256 and summary request ID.
- Failed/denied results are excluded. Active Tool summaries are transient to the logical turn and are not written to historical summary persistence. If generation fails, the existing historical summary and P8.5 compaction paths remain available.
- Focused Python tests were added for exact source identity, original-content retention, completed-result summary substitution and failed-result exclusion. They have not yet been run by the user.

**Native revision support (`napolonia/llama.cpp`, `bettervramd-vmm`):**

- `d33bfa922caccc4d46a84138f350c33f1b864514` allows the distinct `native_tool_result_summary` active-turn provenance origin, validating role=tool, matching call ID, active turn, completed status, Tool name, source SHA-256 and summary request ID.
- Revision-order and protected-entry comparison normalize a completed raw Tool result and its derived summary to the same protected Tool-result protocol slot. This permits content substitution while retaining the exact call slot and ordering across subsequent candidate revisions.
- `42d318b2c9c60292239b0d97bd17cc2adfe84f19` extends the native IPC continuation test to revise a completed Tool result into a derived summary and assert that the routed continuation retains the role=tool message and call ID.

**Current verification status:** only the earlier native provenance checkpoint is user-verified. The native summary-revision test and new Python active-result tests require user execution. No builds/tests were run by ChatGPT.

Next: user runs native `test-server-ipc` again, then focused Python `tests/test_context_session.py tests/test_context_summarization.py`. Inspect any failures before extending Group E to additional edge cases. Keep image-specific summarization deferred as requested.
### Group E active Tool-result implementation refinement (2026-12-22)

Additional implementation commits after the initial Group E checkpoint:

- Application source identity helpers: `648cc66e69675e2caf332c5ba51128eff88fa325`.
- Source identity/material tests: `b0ebd30f6c9468138098664c4eaee8222f0816f4`.
- Managed Context capture and transient active Tool-result summarization: `4d7f74e3bf4967da4594fffe958c06c35c967e84`.
- Pin logical turn identity in each session: `85a0f9b000c723f6b666ac400e7d1eff10fcd435`.
- Session tests for completed-result summary substitution, failed-result exclusion and original-source retention across continuation: `ccfe3c476ed8ee78c9dec86f97f4e0516a49d32f`, `3ded77b2b5ee644519edf83c3c4e3a8de6aa1674`, `ee9c46493749cd62ec602f63d6b946636829115d`, `40ac54bd23908ca9ca8714adde1a614d3dbb9ea1`.
- Native candidate validation now checks exact assistant Tool-call IDs and role=tool result call identity: `7428e872c7bdacb83b729e08aba74b78e944a4b7`.
- Native revision validation binds a derived summary to a previous completed result and preserves an already-applied summary's request/source identity and content: `13ffd1c0fae890971c4a22e7f651a49aee69b92d`, `354487cd78d09a847905f607498f0435d84308a2`, `59c1144f53726514badfd0654c6426e1c846141f`, `9d42ab4f6079cb3af4dd4c7071e5afe15c71bbb6`.
- Native IPC continuation test now substitutes a completed result with a derived summary and checks the routed role=tool message/call ID: `42d318b2c9c60292239b0d97bd17cc2adfe84f19`.

**Current user verification required:** the user's prior native 1/1 pass predates these derived-summary validator and test changes. Please rerun native `test-server-ipc`, then run the focused Python summarization/session tests. ChatGPT has not executed tests or builds.

Suggested native command from `~/llama.cpp`:
```bash
{ cmake --build build-cuda --target test-server-ipc -j2 && ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure; } | wl-copy
```

Suggested application command from `~/projects/betterVRAMd`:

```bash
{ .venv/bin/python -m pytest -q tests/test_context_session.py tests/test_context_summarization.py; } | wl-copy
```

**Implementation behavior to review after tests:** active result source records are retained per logical turn across Tool continuation stages; only `status="completed"` results paired to the assistant Tool-call name and exact `tool_call_id` are eligible. The candidate keeps the original role=tool and call ID, replacing only content. Source result material is held separately from the derived candidate. Failed/denied outputs are not sent to the summarizer. Active result summaries are not persisted to the historical summary table.
### Group E later-stage active Tool-result re-summary checkpoint (2026-12-22)

**Previous checkpoint verification received from the user:** Python `tests/test_context_session.py tests/test_context_summarization.py`: **41 passed**. Native `test-server-ipc`: **1/1 passed**. Those results verified the initial active Tool-result summary substitution and continuation retention.

**Architecture requirement addressed next:** Sections 6.5, 6.7 and 7 require a later Tool-resumed stage to be able to request a new bounded summary when it needs detail absent from the prior summary. Every re-summary must use the preserved original Tool result, not the previous derived summary.

Implementation updates now committed, pending user verification:

- `b24e2c0dc9bbe58a803ef2c6f7164977a47d22f2` updates `ManagedContextSessionStore` so each completed Tool result may be summarized at most once per Context stage. The previous all-turn attempted-call guard remains as a compatibility/diagnostic list; a new stage-key list prevents repeat generation during same-stage candidate revisions while permitting a later stage to re-summarize.
- The active candidate lookup now recognizes both original `native_tool_result` and prior `native_tool_result_summary` entries. It verifies the prior summary's source digest and Tool name against the preserved original result, then builds the next summary from that original result material.
- `e27b0cb27f61995d870db5695aebcc0483281d89` extends the Python session test through a second pressured stage. It checks a new summary request ID, stable original source digest, and that the second generator input does not contain the prior summary text.
- `d26ef735c945699f6155fcdbdce5e0cef7b843dd` updates native revision validation to permit a refreshed summary only when the exact Tool call, Tool name and original-source SHA-256 remain the same. It still requires a valid summary request ID and summary content, and prevents the summary slot from disappearing.
- `ba5e263056f37c1d48af4afef4a9efad895f6576` extends the native IPC continuation test through two successive derived-summary revisions, with a fresh request ID and fresh validation before acceptance.

**Verification status:** the 41 Python passes and native 1/1 pass above predate these later-stage re-summary changes. The new Python and native test paths are not yet user-verified. ChatGPT has not run tests or builds.

Suggested application command from `~/projects/betterVRAMd`:

```bash
{ .venv/bin/python -m pytest -q tests/test_context_session.py tests/test_context_summarization.py; } | wl-copy
```

Suggested native command from `~/llama.cpp`:

```bash
{ cmake --build build-cuda --target test-server-ipc -j2 && ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure; } | wl-copy
```

Image-specific summarization remains deferred as requested. Keep the scope on text/structured completed Tool results and preserve the original multimodal source and native processing paths unchanged.
### Required handoff update at each session boundary

Before ending a session, update this document with:

1. The last completed task group/checkpoint and any partially completed items.
2. Exact files/functions changed and relevant commit SHAs in each repository.
3. Decisions confirmed, unresolved implementation questions and discovered follow-up dependencies. Do not reopen settled architecture decisions.
4. Focused test/build commands for the user to run, plus results only after the user reports them. Never imply unrun tests passed.
5. The single next task group and its first concrete inspection or implementation action.
6. Any known regressions, blocked tasks, or scope changes, keeping unrelated test-suite reconciliation separate from P8.6.

A new ChatGPT session must:

1. Read this slice document first, including the tasklist, current handoff and latest checkpoint.
2. Inspect the current GitHub branch heads and source state in both repositories as relevant; do not trust recorded SHAs as proof that no later changes exist.
3. Re-read the main [Context Management Architecture](CONTEXT_MANAGEMENT_ARCHITECTURE_TEMP.md), especially Sections 5-7, 9-11, 15-17 and 20-21, plus the [P8.5 Budgeting and Compaction slice](CONTEXT_P8_5_BUDGETING_COMPACTION_SLICE_TEMP.md).
4. Confirm the current P8.5 implementation and test baseline from repository source and recorded user-run results before changing code.
5. Resume from the last recorded task group without restarting completed groups or asking the user to repeat decisions already recorded here.
6. Use GitHub tools only for implementation and leave all test/build/runtime execution to the user.

### Group E multiple-result and lifecycle cleanup regression checkpoint (2026-12-22)

**User verification:** after adding multiple-result coverage, the user ran:

```text
42 passed in 0.85s
```

Command:
```bash
.venv/bin/python -m pytest -q tests/test_context_session.py tests/test_context_summarization.py
```

This verifies the second-stage active Tool-result re-summary path and the new case with two completed Tool results in one logical turn. The multiple-result test asserts distinct Tool-call identities, source fingerprints, summary request IDs and model-facing summaries, while both original result payloads remain in the session's retained source map.

**Additional cleanup regression tests authored, pending user verification:**

- `tests/test_worker_process_integration.py` now verifies `WorkerProcess.run_model_turn()` discards transient active Tool-result state on both successful logical-turn completion and an exception/cancellation path. This exercises the existing unconditional `finally: session_store.discard_turn(turn_id)` lifecycle boundary.
- The existing real subprocess cancellation/teardown test now uses managed Context mode, seeds transient active-result state, and asserts Worker shutdown clears the session store through `_clear_state()`.
- No production code changed. Source review confirmed `run_model_turn()` spans the full native logical turn, including Tool pause/resume, and discards the session in `finally`; Worker process teardown clears the full session store. Summary candidate generation builds replacements locally and applies them only after all eligible results have been processed, so a generation exception does not partially substitute results.

Application test commits:
- `4f1ee27b00db5d26c163c63dc046ed2a4b9e4d7d` — add multiple completed Tool-result source and summary coverage.
- `4c8aac6d5954b4c2e7c58055a5c6963a6915194d` — correct request-ID delimiter parsing in that test.
- `f80784a978997ce9fec199021492b818c6c5b99a` — test active Context state cleanup on successful and exceptional logical-turn exit.
- `6851d626fdbe27c3a161db00beaa001a3ebd2494` — seed the managed Context policy in the Worker cleanup fixture.
- `2bc77b9df0312d1d4aaf78dac6727e424b110106` — assert real Worker shutdown clears transient Context state.

**Focused user verification pending:**

```bash
.venv/bin/python -m pytest -q tests/test_context_session.py tests/test_context_summarization.py tests/test_worker_process_integration.py
```

No native changes are part of this checkpoint. The next Group E review after this run is to verify the remaining source lifecycle edge cases, especially logical-turn completion and the failure fallback preserving original results, before considering the Group E exit gate. Group F remains untouched.


### Group E failure-fallback and logical-turn completion review (2026-12-22)

- Source review confirmed active Tool-result summary generation is optional and atomic: generation/validation exceptions return no replacement candidate, after which preparation continues through historical-summary handling and the existing P8.5 oldest-first compaction path. Original Tool-result messages remain in the session's pinned source map.
- Added `test_active_tool_summary_failure_preserves_original_and_falls_back_to_history_compaction`. It injects a summary-generation failure, verifies the completed Tool result and its provenance remain original, and verifies the oldest eligible historical turn is compacted instead. User execution is pending.
- Logical-turn completion source review: `VRAMDAPI._persist_conversation_request()` skips intermediate Tool-call-only request results, then persists the final assistant response together with `completed_tool_protocol_messages` through `ConversationDatabase.append_assistant_response()`. The canonical Tool-call/result exchange therefore enters ordinary conversation history only with the completed logical assistant turn; Worker `run_model_turn()` independently discards transient Context state in its `finally` block.
- Test-only commit: `f8bac9ec5a9eee546fc581e923adcb8de47ce327`.
- Focused user-run verification pending:
  ```bash
  .venv/bin/python -m pytest -q tests/test_context_session.py tests/test_context_summarization.py tests/test_worker_process_integration.py
  ```
- Group E remains open until this regression test is green and the remaining acceptance coverage is reviewed. Group F has not started.


### Group E closeout (2026-12-22)

**User verification:** `.venv/bin/python -m pytest -q tests/test_context_session.py tests/test_context_summarization.py tests/test_worker_process_integration.py` — **48 passed in 1.48s**.

Coverage and review:
- Multiple completed Tool results retain distinct call IDs, Tool identities, source fingerprints, summary request IDs and original source payloads.
- Failed Tool results are not sent to the summarizer. Source inspection confirms capture and substitution both require `status == "completed"`, exact Tool-call/result association and active-turn provenance; pending, incomplete, failed and unavailable results cannot qualify.
- Later Tool-resumed stages can request a new summary from the preserved original result, with a new request ID and stable source digest.
- Summary generation failure leaves the original Tool result and provenance untouched, then falls back to historical summary handling/P8.5 oldest-first compaction. The regression test also verifies active Tool provenance indices are correctly reindexed after compaction.
- Worker tests verify transient state is discarded after successful logical-turn completion and exceptional/cancellation exit, and cleared on actual Worker shutdown.
- API tests `test_native_tool_protocol_is_persisted_with_the_assistant_response`, `test_approved_native_tool_result_completes_saved_protocol_pair` and `test_streamed_chat_context_is_refreshed_before_worker_submission` cover completed Tool-call/result protocol persistence and replay as part of the assistant response.
- Native `test-server-ipc` was user-verified at 1/1 passed after the two-revision active Tool summary continuation test was added.

Recent closeout commits:
- `f8bac9ec5a9eee546fc581e923adcb8de47ce327` — summary failure fallback regression test.
- `69d129923c81b9ab24b3d95ee878926577b2a72a` — correct expected provenance reindexing after fallback compaction.

**Disposition:** Group E exit gate is satisfied. No production code changed in these final checkpoints. Group F is the next group; begin with a focused review of existing content-free Context diagnostics and typed failure propagation before making changes. Group G/H remain untouched.


### Group F diagnostics and failure-path reconnaissance (2026-12-22)

Initial source inspection before implementation:

- `ManagedContextSessionStore.get_diagnostics()` currently reports managed mode, outcome, retention policy, stage/revision counts, compaction counts, last native measurements/budget, and optional typed error code/details. Existing tests assert the diagnostics are content-free.
- It does not yet report summary attempts, accepted/rejected summary counts, summary source category/coverage counts, or which candidate revisions involved summary substitution. The active Tool summary attempt/source state is retained internally in the session but is not exposed as aggregate diagnostics.
- Active Tool summary generation currently catches all generation/validation exceptions and returns to the established fallback path. This preserves the request but loses the summary-specific failure classification from diagnostics. Group F must make the operation observable without converting an optional summary failure into a request failure.
- Worker `run_model_turn()` attaches Context diagnostics to typed Context failures and preserves their code/details on the exception. Its `finally` still clears the transient session after the complete logical turn. The no-session fallback currently emits only mode/outcome/error code and bounded error details.
- `ContextEventExecutor` keeps IPC reader callbacks non-blocking and has explicit stop/fail-pending behavior. Inspect its reply/error handling alongside Worker/backend/Manager request records before changing propagation.
- Existing `tests/test_context_session.py` already verifies content-free base diagnostics; Worker integration tests cover transient state cleanup. No Group F implementation changes have been made.

**Next Group F action:** trace one Context summary failure and one mandatory budget failure end-to-end from session/executor through Worker/backend and API request details. Then define the smallest content-free diagnostic fields and typed propagation tests before editing production code.

### Group F typed failure propagation checkpoint (2026-12-22)

- Source trace confirmed that WorkerIPCRemoteError already carries native code and details, and LlamaCppBackend.run_model_turn() already preserves both on its InferenceRequestError. WorkerProcess.run_model_turn() also attaches content-free Context diagnostics before its unconditional transient-session cleanup.
- The previous loss occurred above the backend: Manager reduced a failed request to an error string, Scheduler retained only that string, and synchronous Manager.run() reconstructed a generic RuntimeError. The API then replaced all non-overflow failures with inference_failed.
- Added error_code and error_details to Scheduler-owned InferenceRequest records. Scheduler.fail() validates the Context code namespace, copies the bounded details mapping, and detached request snapshots deep-copy those details.
- Manager now carries only typed context_* codes/details into failed request records. Synchronous execution reconstructs an InferenceRequestError with the original code/details and attaches the partial result's Context diagnostics when available.
- API non-streaming, direct SSE, and queued SSE error paths now preserve typed Context codes/details while continuing to use safe authored messages rather than arbitrary exception text. Queued streaming reconstructs the typed failure from its Scheduler request record rather than flattening it to RuntimeError. context_budget_exceeded receives a request-appropriate 400 message describing the usable input budget after eligible history compaction; other typed Context failures remain sanitized 500 responses.
- Added regression coverage for non-streaming/direct-SSE/queued-SSE Context budget errors, synchronous Manager error reconstruction, Request details serialization, and detached Scheduler error-detail snapshots.
- The optional active Tool-summary failure remains non-fatal: its attempted/rejected counters and stable failure classification are exposed in successful request diagnostics, while the original Tool result remains available for fallback. No summary body or Tool-result content is included in diagnostics.
- Commits: e8488d7 (Scheduler request fields), 85c4b55 (Manager propagation), ca7fea5 (API propagation), 5aa5f91 (accurate budget guidance), 115dd9d (detached snapshots), a203fd7 (queued SSE propagation), plus focused regression tests.
- Verification: user ran the combined focused Group F suite on 2026-12-22: 347 passed in 155.04 seconds across context session/summarization, Worker process, Context event executor/IPC transport, Worker IPC/turn IPC, Manager queue/shared-worker abort, and API server tests. This verifies the implemented diagnostics and typed failure propagation across the focused integration surface. Group F remains open only for final source review and any remaining diagnostics/failure-path coverage required by its exit criteria.


### Group F final source review and closeout (2026-12-22)

**User verification:** the combined focused Group F suite passed: **347 passed in 155.04 seconds**. The command covered:

```bash
.venv/bin/python -m pytest -q \
    tests/test_context_session.py \
    tests/test_context_summarization.py \
    tests/test_worker_process_integration.py \
    tests/test_context_event_executor.py \
    tests/test_context_ipc_transport.py \
    tests/test_worker_ipc.py \
    tests/test_worker_turn_ipc.py \
    tests/test_manager_queue_submission.py \
    tests/test_manager_shared_worker_abort.py \
    tests/test_api_server.py
```

Final source review confirmed:

- Managed Context diagnostics report aggregate summary attempts, accepted/rejected counts, per-source counts, covered-source counts, last stable failure code, candidate revision and native stage measurements. They emit no source IDs, Chat text, Tool-result payloads or summary bodies. Tests assert both the expected fields and absence of source content.
- Active Tool summary generation constructs all replacements before applying them. A generation/validation failure leaves the original candidate and retained source unchanged, records a content-free rejection, and continues through historical-summary/P8.5 fallback. The focused failure test verifies the original Tool result remains present and unchanged.
- Historical summary publication is performed through the derived-summary persistence adapter with the pinned manifest/timeline generation; the candidate is only revised after publication and candidate validation succeed. Publication/candidate rejection is recorded as a stable summary failure rather than converted into a request failure.
- Native IPC validates Context error envelopes against an explicit code allowlist and a numeric-only details-field allowlist. The Python Scheduler validates the context_ code namespace and Mapping shape before mutating request status, then deep-copies error details into request records and detached snapshots.
- Manager preserves typed Context failures across queue submission and synchronous reconstruction. API non-streaming, direct SSE and queued SSE paths preserve the typed code/details while returning authored safe messages rather than arbitrary exception text.
- Worker logical-turn dispatch discards per-turn Context state in its unconditional finally path. Worker shutdown clears the session store; the Context executor fails pending operations on shutdown, and transport failure closes the backend so native waiters are released. Existing focused executor, IPC transport and Worker lifecycle tests cover these boundaries.
- The reviewed code preserves canonical Chat history and original Tool execution results. No remaining Group F source or test gap was identified that warrants expanding this checkpoint.

**Closeout disposition:** Group F exit gate is satisfied. No further Group F production changes are required. Groups G and H remain pending and are not started by this closeout.


### Group G initial coverage map (2026-12-22)

Group F is closed. Group G has started with a read-only comparison of its acceptance checklist against the current application tests; no Group G code or tests have been changed yet.

**Coverage already present:**

- Session-level historical summary generation/publication, cache reuse, source identity validation, candidate replacement and concurrent logical-turn isolation: `tests/test_context_session.py`, `tests/test_context_summarization.py`, and `tests/test_conversation_database.py`.
- Active Tool-result summaries, multiple distinct results, re-summary from original content, failed-result exclusion and fallback: `tests/test_context_session.py` and `tests/test_context_summarization.py`.
- API context reconstruction and provenance for persisted/active Tool protocol, attachments, Library dependencies and canonical-history preservation: `tests/test_conversation_api.py`.
- Retry, edited-prompt, branch and regenerate request reconstruction: existing conversation/API tests cover those entry paths. The retry/edit/branch summary-manifest assertions currently use fixtures whose selected context has no eligible summary prefix; they correctly assert `context_summary_source is None` rather than claiming summary coverage.
- Native continuation/revision behavior for active Tool-result summary substitution and two successive summary revisions: user-verified native `test-server-ipc` coverage.
- Typed failures, diagnostics and the Worker/IPC cleanup boundaries: Group F's 347-pass focused suite.

**Specific cross-path gap identified:** current API preparation tests do not positively prove that a persistent queued request with enough eligible older history produces a non-empty historical summary source manifest and passes that exact manifest into the managed Context preparation contract. Existing retry/edit/branch fixtures intentionally do not exercise that condition.

**Next concrete action:** add one focused API preparation regression using multiple complete historical exchanges plus a current user message. Assert that the generated summary-source manifest covers only the exact eligible contiguous older prefix, excludes the protected recent tail/current request, and remains aligned with the prepared structured messages/provenance. Reuse the resulting prepared request in the existing managed-session test boundary if that can be done without introducing a broad integration fixture. Do not change context selection or force a summary manifest into the existing retry/edit/branch fixtures.

Group G remains open. Multimodal accounting after summary substitution, exact-fit/repeated-revision cases, invalid-summary and summary-budget exhaustion paths, and the complete cross-path matrix still require review before Group G can close.


### Group G reduction-order review correction (2026-12-22)

The previous discrepancy note was too broad and is superseded by this correction.

**Confirmed intended cache behavior:** Section 6.3.1 of the main architecture explicitly allows reuse of a saved summary when its manifest proves it matches the authoritative active-chat snapshot. The current session does this on the first over-budget validation. If the cached-summary candidate still exceeds the usable budget, it marks that lookup/generation attempt complete and falls through to P8.5 oldest-first compaction on the next native remeasurement. This is correct; do not move a valid cache lookup behind compaction.

**Remaining ordering issue on a cache miss:** the current `ManagedContextSessionStore._validate()` also attempts *new historical summary generation* before `choose_oldest_removable_turn()`. It attempts active Tool-result summarization even earlier. That does not follow the conservative order in P8.6 Section 6 and architecture Sections 6.3.2 and 6.7: first reduce eligible historical context progressively, then use generated historical summaries for material that still needs a compact representation, and summarize active Tool results only when they remain the source of pressure. A cache hit is the explicit reuse optimisation; it does not justify generating a new summary before the compaction strategy has been applied.

No production behavior has been changed by this review correction. The Group F 347-pass result remains valid for diagnostics and failure propagation, but it does not verify this Group G ordering.

**Next concrete action:** trace how the pinned historical-only summary manifest, current candidate, and native revision validator represent a summary after P8.5 has removed older turns. Establish the smallest compatible way to generate a summary after historical compaction without reintroducing removed messages, duplicating retained turns, or weakening native provenance/order checks. Add focused session and native IPC regressions for cache-hit-then-compaction and cache-miss-compaction-before-generation. Then continue the remaining Group G cross-path acceptance review.


### Group G reduction-order implementation checkpoint (2026-12-22)

The cache-miss ordering gap identified above has now been addressed in the application and native IPC contracts. This checkpoint supersedes the earlier "Next concrete action" paragraph; it does not yet close Group G because user-run verification is pending.

**Implemented application ordering:**

1. On the first over-budget validation, attempt to reuse a cached historical summary whose persisted artifact and source manifest match the pinned timeline/source identity.
2. If no valid cache is available, compact one oldest eligible complete historical turn and re-route/re-measure. Repeat until the candidate fits or no eligible historical turn remains.
3. Only after the pinned eligible historical prefix has been fully compacted, generate and publish a new historical summary from the preserved original source messages. The summary replaces that exact compacted prefix in the model-facing candidate; it does not restore canonical history.
4. If pressure remains after historical reduction/summary, attempt active completed Tool-result summarisation. Original Tool results and protocol identity remain intact.
5. Every structural change advances the candidate revision and returns through native template/multimodal processing and measurement.

The generated historical summary path now verifies that every message in its pinned summary manifest is present in the session's compacted-message set and absent from the current canonical candidate before generation/publication. Historical summary substitution also reindexes active-turn provenance after the candidate array changes.

**Native IPC revision contract:**

- A newly introduced historical summary may replace the exact oldest-first canonical prefix already removed by earlier compaction revisions.
- The summary remains bound to the pinned canonical summary manifest and exact source message IDs.
- The revised candidate may not retain any canonical message represented by that summary, preventing duplicate source-plus-summary inclusion.
- The summary must precede the remaining eligible historical tail.
- Existing historical summaries remain protected across subsequent revisions; the new-summary exception does not weaken the existing preservation checks.
- The native revision subsequence check ignores only the newly introduced summary slot and canonical source IDs it represents. All other retained source identities and relative ordering remain enforced.

**Regression coverage added/updated:**

- Cached summary reuse followed by further oldest-first compaction when the cached candidate remains over budget.
- Cache-miss path that compacts multiple complete turns before generating/publishing one summary over the exact compacted prefix.
- Active Tool-summary failure occurs only after historical compaction has been attempted, and the original Tool result remains unchanged.
- Native IPC accepts the sequence canonical candidate → compacted candidate → historical summary candidate → accepted candidate.
- Queued API preparation produces a non-empty historical summary manifest for multiple complete older exchanges while excluding the protected recent turn and current request.
- Active-turn provenance indices are asserted after summary substitution.

Application commits for this checkpoint include:
- `93d02a7a6a3173657826a4391587c75fbdd87d6e` — reduction ordering.
- `2fbf4f747cebf6acc3c4a52a00bff868e3a41527` — active provenance reindexing after summary substitution.
- `712aaae472fd7d73e9bd87003225fd926f3e942f` — require the complete compacted prefix before generation.
- `02863ab21766fe30436305f18e9ba9171e063277`, `be7fad97db538e65bf55f3f73432036af044dfb6`, `07a8a7ede1db0f45c3cd93882421f8e35de2693d`, `a393ed0bd191c9ba09d7426f05c61a6952bbbce9`, `95c47ea9c119db400cf1ffca47eec218e3a56e36`, `b10219941b6045fe95a21f509ba18ac8a879c53b`, `823e79f6a2bedb43a21af67af5d2ef49da54a8b1` — Python/API regression coverage and fixture alignment.
- Native llama.cpp commits: `17a39b7f8b9c93f7e25249209f691d6a1fae3916` — revision validation; `2dfff7dcd3e4b48e7c4aac5899ce36e50088b114` — post-compaction summary regression.

**Verification pending:** run the focused application suite and native IPC test on the local checkouts before treating this implementation checkpoint as accepted. After those pass, complete the remaining Group G source review for exact-fit/invalid-summary/budget-exhaustion and cross-path coverage, then Group G can close and Group H live model verification can begin.


**Additional Group G acceptance review (2026-12-22):**

- The API positive-manifest gap is covered by `test_queued_context_preparation_pins_summary_prefix_and_protects_recent_tail`: three completed historical exchanges plus a current request produce a non-empty manifest for the oldest eligible prefix, excluding the protected newest exchange and current request.
- Multimodal remeasurement is covered in native `test_historical_summary_can_replace_compacted_prefix`: the current request retains an image part through compaction and post-compaction summary substitution, and each native route validation supplies multimodal measurements including `mtmd_used` and `media_position_count`.
- Exact-fit and repeated oldest-first revision coverage already exists in `tests/test_context_policy.py` (`test_exact_budget_boundary_accepts_without_revising_the_candidate`, `test_compaction_repeats_one_complete_turn_per_native_validation_until_exhausted`, and `test_managed_session_revises_oldest_turn_then_accepts_fresh_measurement`).
- Malformed/incomplete summary output, invalid source contracts, duplicate metadata, and summary input/output budget rejection are covered by `tests/test_context_summarization.py`; persisted artifact identity validation is covered by `tests/test_context_summary_persistence.py`.
- The earlier Group E/F notes describing active Tool-summary failure as falling back to historical compaction are superseded by the corrected order: eligible history compaction happens first; active Tool-result summarisation is attempted only after historical reduction/summary work. A failed optional Tool summary leaves the original result intact and the request fails only if the remaining mandatory candidate still cannot fit.

- Follow-up hardening/coverage commits: `5b354c221aed9978e97fb9151f5165de50a36178` — validate source IDs before set membership; `2d0b32596c3a03793f089afd02e7f693e20956a5` — assert active provenance reindexing after cache reuse; `8bce5ea1fe0f8d72fc83e6fe6e7ca68b7663863` — clarify the active Tool failure test name; `5dffc66752eac3cfcab34c2a256467ffb6815518` — preserve multimodal current-request content and native measurements through post-compaction summary revision.
- `95830673b67cb41cf5acde743197c933b5a1aca7` — verify historical-summary generation failure after compaction leaves canonical source intact and reports a content-free failure diagnostic.
### Group G final verification and closeout (2026-12-22)

**User-run verification:**

- betterVRAMd focused Context/P8.6 suite: **216 passed in 45.09 seconds**.

  ```bash
  .venv/bin/python -m pytest -q \
      tests/test_context_session.py \
      tests/test_context_summarization.py \
      tests/test_context_policy.py \
      tests/test_context_summary_persistence.py \
      tests/test_context_source_manifest.py \
      tests/test_conversation_database.py \
      tests/test_conversation_api.py
  ```

- llama.cpp native IPC build completed and test-server-ipc passed: **1/1 passed in 3.13 seconds**.

  ```bash
  cmake --build build-cuda --target test-server-ipc -j2
  ctest --test-dir build-cuda -R '^test-server-ipc$' --output-on-failure
  ```

**Final Group G review disposition:**

- The API positive-manifest test proves that the oldest eligible contiguous historical prefix is pinned while the protected recent turn and current request remain excluded.
- Native IPC regression coverage verifies post-compaction historical-summary substitution, preservation of current-request multimodal content, and fresh native measurements after candidate revision.
- Exact-fit and repeated compaction, malformed/incomplete summary output, invalid source contracts, duplicate metadata, summary input/output budget rejection, persisted artifact identity, failed historical summary generation, and active Tool-result fallback are covered by the focused tests identified in the preceding Group G acceptance review.
- The native revision validator accepts only the exact compacted prefix represented by the new summary, prevents simultaneous retention of represented canonical messages, preserves summary ordering, and retains identity/order checks for all other candidate content.
- The common_json indexed-erasure compatibility issue found during the native build was corrected by removing matching entries in reverse index order using the supported erase(size_t) API. The subsequent native build and IPC test passed.
- The two server_http_req::context_stage missing-initializer compiler warnings are non-fatal and unrelated to the Group G change; they are intentionally left outside this slice.

**Closeout:** Group G cross-path regression and acceptance coverage is complete. No further Group G implementation changes are required. Group H live model verification is the remaining P8.6 checkpoint.


## 12. Group H — Live model verification operating instructions

**Status:** Not yet started. This section is the operating contract for the assistant-assisted live verification. Groups A-G remain closed and must not be reopened unless a concrete live-test result demonstrates a defect.

### 12.1 Objective and authority


**Authority clarification (2026-12-23):** The user has since explicitly delegated Group H runtime inspection and WebUI/browser operation to the assistant through Desktop Commander, including headless Chrome where useful. This supersedes the user-operated-only restrictions above. The user retains control over model/configuration changes and any source/config/runtime modifications; do not make those without explicit approval. This clarification records the standing test authority. It does not require Commander for documentation work, and the present document update is performed through Git/GitHub only.

Verify the P8.6 behavior through the running betterVRAMd WebUI and live Worker/model path. The purpose is to establish observable runtime evidence for the agreed acceptance criteria, not to perform exploratory product testing or redesign Context Management.

**User-controlled actions**
- The user operates Chrome/WebUI and submits all Chat messages/prompts.
- The user chooses the model and generation settings, and approves any model, Tool, or other runtime action.
- The user decides when to start, stop, reload, or reconfigure betterVRAMd, Workers, models, Chrome, or Commander.
- The assistant must not submit messages, click UI controls, invoke Tools, or change runtime state unless the user explicitly delegates that exact action.

**Assistant responsibilities**
- Inspect runtime state and relevant logs using the connected Desktop Commander device.
- Correlate each user-submitted WebUI request with API/Worker/native log events using request, turn, stage, revision, and other available identifiers.
- Read the content-free Context Management diagnostics and verify candidate revisions, native remeasurement, compaction, summary attempts/acceptance/rejection, source coverage, and cache behavior.
- Compare evidence with the acceptance criteria in this document and the main Context Management Architecture.
- Report what is proven, what is not yet proven, and the next smallest useful user-operated test.
- Preserve a concise evidence record in this section as Group H progresses. Do not mark a check complete merely because the UI returned a successful answer.

### 12.2 Desktop Commander access and tool requirements

Use the user's connected Desktop Commander remote device as the primary runtime-inspection bridge. After connection:

**Current connection finding (2026-12-22):** HRamosPC is online on Commander Remote 0.3.9. Its reported `allowedDirectories` is an empty array. Commander explicitly defines an empty array as **full filesystem access**, not as no access. Treat this as broad authority: use only the specific project/log paths required below, remain read-only, do not enumerate unrelated personal files, and do not change Commander access configuration. The user has not authorized writes or runtime changes through Commander.

1. Call the device-list operation and identify the user's online computer. If multiple devices are online, select the device that contains the WSL betterVRAMd checkout and active runtime.
2. Read the Commander configuration. Confirm the selected device, operating system/shell, allowed directories, and whether access is limited to the required paths. Do not broaden allowed directories or change Commander configuration without the user's explicit approval.
3. Confirm read access to:
   - `/home/hramos/projects/betterVRAMd` (or the actual resolved WSL checkout path if different);
   - `/home/hramos/.local/share/vramd/logs/vramd.log`;
   - the corresponding `llama-server.log` in the same runtime log directory;
   - the active betterVRAMd process/runtime information.
4. Prefer direct file reads and process listings for inspection. Use bounded log tails or targeted searches around a correlated request; do not dump entire large logs into the conversation.
5. Use shell commands only when direct file/process tools cannot answer the question. Keep commands read-only by default. Do not run test suites, rebuild binaries, edit files, or invoke application/Tool endpoints as part of live verification unless separately requested and approved.
6. Keep the existing WebUI session and model process intact. Do not launch a second betterVRAMd instance or second model server.

**Minimum useful Commander capabilities:** device discovery, configuration inspection, authorized file reads, process listing, and (if needed) read-only shell execution plus process-output reading. These are sufficient for log/runtime correlation.

**Chrome/browser access:** The user's Commander startup output reported `Downloading Chrome: 100%`, but the currently exposed Commander tool list contains no browser-specific navigation, screenshot, DOM, or click operation. Do not infer browser-control capability from the download message alone. Do not assume headless Chrome is required. The user remains the WebUI operator, so direct browser automation is not a prerequisite. If browser visibility later proves necessary, prefer the existing interactive Chrome session. Only consider Chrome DevTools/headless mode if a specific verification gap cannot be closed from logs or the existing session, and ask the user before launching Chrome with debugging flags, opening another browser instance, installing browser tooling, or changing browser state. Never treat a headless browser as a substitute for the user's real WebUI conversation.

### 12.3 Initial read-only baseline

Before the first Group H prompt:

- Confirm the expected betterVRAMd checkout/branch and record the current commit.
- Confirm the API and Worker/model processes already running; record PIDs and model identity/state where visible.
- Confirm the effective runtime Context Management configuration from the live application/configuration path. Do not infer live values from `config/default.toml` alone.
- Confirm the active log paths and establish a timestamp/log-tail baseline.
- Confirm the WebUI-selected model matches the model the user intends to test.
- Record the model context capacity and effective request generation settings shown by the WebUI/runtime. Do not ask the user to configure controls that do not exist in the UI.
- Do not change any of these values. If an important value cannot be observed, state that it is unknown rather than guessing.

The readiness request already completed with Voltron `voltron-1.4-mini.Q8_0`, 4096 context capacity, 512 output reserve, temperature 0.2, top-p 0.8, and a 216-position input. It returned `P8.6 LIVE TEST READY`, with Context Management accepted at stage 1/revision 0 and no compaction or summary activity. This is a readiness check only, not evidence of summary generation or cache reuse. Reconfirm live settings before relying on them.

### 12.4 Test execution protocol

For every test:

1. Explain the single behavior being tested and the prompt shape to submit.
2. Wait for the user to submit it through the WebUI and provide the resulting request details/diagnostics or confirm completion.
3. Use the request/turn identifiers and timestamps to locate the exact runtime log sequence. Do not attribute unrelated log entries to the test.
4. Inspect the complete relevant sequence, including native validation/revision events and Worker Context diagnostics where available.
5. Verify the expected behavior against the acceptance criteria below. Distinguish direct evidence from inference.
6. Ask for the next user action only after the current request has been analyzed.
7. Do not silently change the test, generation settings, model, configuration, or runtime to make a result pass.

Keep prompts bounded and use multiple separate WebUI messages to build history. Avoid a single oversized current prompt, because the current request is protected and would test mandatory-content overflow rather than historical summarization.

### 12.5 Live acceptance evidence

Record evidence separately for each item. A successful answer alone does not satisfy an item.

- [ ] **H1 — Readiness/baseline:** selected Worker/model is usable; ordinary request passes native measurement and returns normally. Already observed once as the readiness check above; repeat only if the runtime/model/configuration has changed.
- [ ] **H2 — Ordinary history without pressure:** a request whose complete candidate fits is accepted without unnecessary summary generation. Diagnostics should show no summary attempt.
- [ ] **H3 — Historical compaction under pressure:** with enough complete eligible historical turns, the oldest eligible turn(s) are compacted first; each changed candidate is reprocessed and remeasured; canonical Chat history remains unchanged.
- [ ] **H4 — Historical summary generation:** only after the eligible historical prefix has been fully compacted and pressure remains, a bounded historical summary is generated from the pinned original source, validated, published, and used in a revised candidate. The summary coverage must match the eligible source manifest and exclude protected recent history/current request.
- [ ] **H5 — Historical summary cache reuse:** a later request with a still-valid source manifest reuses the saved summary without regenerating it. If the cached-summary candidate remains over budget, ordinary oldest-first compaction may continue.
- [ ] **H6 — Invalidation/source freshness:** after a source change that affects the summary manifest, stale cached coverage is not reused. Only perform a source mutation if the user explicitly agrees and the mutation is safe for the test conversation.
- [ ] **H7 — Active Tool-result summary (if practical):** under genuine pressure in a Tool-resumed stage, only complete eligible Tool results are summarized; original results and active Tool protocol remain intact; a failed/invalid optional summary does not corrupt or truncate the original.
- [ ] **H8 — Cleanup/failure boundary (if practical):** transient active summary state is cleaned after logical-turn completion/cancellation/failure, and canonical history remains authoritative.

Do not force H7/H8 if a suitable safe Tool workflow is unavailable. Record them as not exercised, not failed.

### 12.6 Evidence and reporting rules

For each request, capture only what is needed:
- user-visible request ID/turn ID and timestamp;
- model and effective context/output settings;
- native stage and candidate revision sequence;
- measured prompt positions, usable budget, output reserve, and safety margin;
- compaction count and canonical message/turn identities omitted from the model-facing candidate;
- summary attempted/accepted/rejected counters, source category, covered-source count, and stable failure code if any;
- evidence that a revised candidate returned through native formatting/measurement;
- final outcome and whether canonical history/source state remained unchanged.

Do not copy full user prompts, private conversation text, Tool payloads, or summary bodies into this document or logs. Use IDs, counts, hashes/fingerprints, and content-free diagnostics wherever possible. If a log line contains sensitive content, do not quote it into the report.

A live check is **PASS** only when the expected state transition is supported by correlated runtime evidence and the corresponding canonical-source invariant is verified. It is **INCONCLUSIVE** when required diagnostics/source evidence is unavailable. It is **FAIL** only when correlated evidence demonstrates a contract violation or a reproducible error. A model answer that is factually imperfect is not by itself a Context Management failure unless it demonstrates summary fidelity loss against facts intentionally included in the test source.

### 12.7 Scope guardrails

- No production code edits during Group H unless a concrete failure is isolated, reproduced, and the user explicitly authorizes a fix.
- No broad test runs, rebuilds, model swaps, configuration changes, browser launches, or Tool execution without an explicit request/approval.
- Do not reopen Groups A-G or modify their implementation based on speculation.
- Do not confuse request-only compaction with canonical-history deletion.
- Do not treat summaries as canonical Chat state or required for a Chat to remain usable.
- Do not claim cache reuse, source invalidation, canonical preservation, or cleanup without direct evidence.
- Keep the live-test sequence small and checkpointed. Update this document with concise results after each accepted checkpoint.


## 13. Additional manual summary-generation flow

This is a second, independent user-controlled flow added alongside the existing automatic Context Management summarization flow. It does not replace, disable, trigger, or otherwise change automatic summarization, its context-pressure conditions, reduction ordering, cache behavior, or fallback rules. The automatic flow remains part of ordinary inference preparation as defined in Sections 4-6 and the main architecture. The manual flow exists so the user can inspect the saved summary and explicitly generate one on demand, with visible progress and a result. Its requests are separate scheduled inference work, not a native Chat logical turn.

### 13.1 Source and persistence contract

- Read the conversation's canonical database history, not a compacted inference candidate or a previously generated summary.
- Build a pinned source manifest from the complete, contiguous user/assistant turns available in that snapshot. An incomplete or non-contiguous source must fail clearly rather than publish a partial artifact as a full-history summary.
- Resolve original message content and attachment/document dependencies from canonical storage. Preserve multimodal source parts supported by the existing bounded summary backend.
- Generate a historical-chat artifact bound to the exact source identity and timeline generation.
- Validate the artifact before publishing it. Publish only if the canonical conversation snapshot is still current.
- Explicit regeneration may replace an existing summary with the same source coverage. Automatic publication retains its existing protection against replacing equal/newer coverage.
- Do not append prompts, assistant output, or progress messages to canonical Chat history.

### 13.2 Scheduler and Worker execution contract

Manual generation is a normal, queued Scheduler inference request with dedicated bounded-summary metadata:

1. The popup submits the selected model and conversation ID to the manual summary stream endpoint.
2. The API captures and prepares the canonical source snapshot and builds the bounded summary prompt.
3. The summary request enters the normal Scheduler queue. It is not executed by calling the backend directly.
4. Scheduler selects the model and the existing Manager/Worker lifecycle wakes or prepares that model's Worker.
5. The request is marked as a Tool-free summary inference, not a native Chat logical turn. It therefore bypasses automatic managed Context preparation and cannot recursively trigger another summary attempt.
6. The Worker backend performs its existing complete-prompt token/MTMD measurement and bounded summary generation. It must not trim the summary source to force it to fit.
7. The API validates the structured result and publishes it only against the unchanged source snapshot.
8. Scheduler applies its ordinary post-completion decision. When the queue is drained, the Worker returns to Sleep. If other work is already queued, normal Scheduler queue policy takes precedence rather than forcibly sleeping a Worker needed by that work.

### 13.3 Live activity log

The popup's activity log is streamed from actual API/Scheduler/Worker progress events. It reports elapsed time and real stage messages, including canonical history capture, source preparation, queue admission, Scheduler start, Worker preparation, summary prompt measurement, model generation, response validation, persistence, and completion/failure.

- Do not synthesize percentage completion.
- Keep the completed log visible in the open popup after generation ends.
- Surface the underlying failure message, not only a generic failure label.
- Progress/log updates must not contain canonical prompt text, summary source content, attachment data, or the generated summary body.
- Closing or switching away from the popup must not redirect one conversation's result/log into another conversation's popup.

### 13.4 Verification status

Implementation has been committed to the vmm-sleep-wake branch. Targeted coverage has been added for Scheduler summary-request admission, Manager dispatch through the Worker backend and post-request Sleep, backend progress milestones, manual API generation/persistence against full canonical history, and explicit same-coverage regeneration.

Manual-flow verification is separate from Group H's automatic-flow verification. The manual flow is not evidence that automatic context-pressure summarization, cache reuse, Tool-result summarization, or automatic fallback works. Conversely, automatic-flow tests do not prove that the popup's explicit Generate action, progress stream, or manual persistence path works.

These tests and the live popup flow remain pending execution by the user. Do not mark the manual flow verified until the focused suites pass and a WebUI Generate action demonstrates the correlated Scheduler/Worker lifecycle, visible progress, and persisted source coverage. Do not alter the automatic Group H acceptance criteria when testing this separate flow.


## 14. Group H initial live findings and unresolved verification (2026-12-23)

This checkpoint records the first live observations and corrects earlier overstatements. It does not close Group H or change the acceptance criteria.

### 14.1 Automatic context-pressure flow

- **H1 — Readiness:** A request using Voltron `voltron-1.4-mini.Q8_0` completed with native llama.cpp context capacity `--ctx-size 4096`, output reserve 512, temperature 0.2, top-p 0.8, and a measured input of 216 positions. Context Management accepted stage 1/revision 0 without compaction or summary activity. This establishes a working native 4096-token context for that Worker/request. It does **not** establish that every internal Context Management setting or budget calculation used 4096.
- **H2 — Ordinary history without pressure:** not yet verified with a clean, correlated request and explicit zero-summary-attempt diagnostics.
- **H3 — Historical compaction:** live testing observed history compaction. No summary generation was demonstrated. The user subsequently checked the Summary UI and found no saved summaries in the tested chats. Record this as **compaction observed only**, not as a complete H3 PASS until the correlated native remeasurement and canonical-history invariants are evidenced together.
- **H4 — Automatic historical summary generation:** **not demonstrated**. An earlier database artifact was created during an oversized-current-request attempt, but its source coverage/eligibility was not validated; it must not be counted as a successful summary. The absence of visible summaries in the Summary UI is additional evidence that successful persisted/user-visible summary publication has not been established.
- **H5 — Cache reuse:** not verified. Earlier attempts did not establish a valid cache hit followed by a correlated inference request.
- **H6 — Invalidation/source freshness:** not tested.
- **H7/H8 — Active Tool-result summary and transient cleanup:** implementation and focused tests exist as recorded in Groups E-G, but live model behavior remains unverified.

### 14.2 Manual Summary UI generation failure

The manual Summary UI flow in Section 13 is separate from automatic H4-H5 behavior.

- The user opened the Summary UI and found no saved summaries in the chats inspected.
- An explicit Generate attempt returned: `The conversation does not contain one contiguous set of completed turns; no partial summary was generated.`
- The application rejected the selected source range and did not publish a partial artifact. This is a source-eligibility failure, not evidence that summary inference itself ran and failed.
- The user's hypothesis that the selected history included an unfinished Tool-calling turn is plausible but **not confirmed**. A Tool exchange is not inherently ineligible once its logical assistant turn is fully completed and persisted. The exact source rows/statuses and the eligibility selector must be inspected before attributing the rejection to Tool use.
- The clean baseline for this separate manual flow is a conversation containing an ordinary contiguous sequence of completed user/assistant text turns, with no active Tool continuation. Generate from that source and verify the streamed Scheduler/Worker activity, persisted artifact, and Summary UI display. Only after that baseline works should a completed Tool-containing turn be tested separately.

### 14.3 Advanced-load context propagation question

A separate configuration-propagation question was identified during readiness review:

- The Worker was loaded with the explicit advanced-load context flag of 4096, and the observed native process arguments included `--ctx-size 4096`. The user confirmed the Worker had been reinitialized with the new advanced-load values rather than merely reusing the earlier default Worker.
- The global Context Management/default configuration still showed 2048. Earlier `context(retained/request)=2048/2048` diagnostics were from older runtime events and do not prove the effective value for the newly initialized Worker.
- Therefore, the native llama.cpp context is confirmed as 4096 for that Worker, but it remains **unknown** whether the explicit advanced-load value is propagated to every internal model/Worker/Context Management setting that should inherit it, or whether one layer still falls back to the global 2048 default.
- This is a hypothesis to investigate, not a confirmed defect. Do not change global defaults or model settings as part of diagnosis.

**First read-only source trace:** follow the `>advance load model` parser and explicit option values through model configuration resolution, Worker creation/reload, native command construction, and the Context Management budget/configuration source. Identify each value's origin (explicit advanced-load option, model-specific saved setting, or global default) and any merge/fallback point. Compare the effective values used by native launch and by Context Management. No source/config/runtime changes are authorized by this investigation note.

### 14.4 Corrected next actions

1. Trace the manual summary eligibility error from the exact UI/API endpoint to the contiguous-completed-turn selector. Establish which persisted message/turn state made the selected range non-contiguous. Do not assume Tool use is the cause.
2. Establish manual-generation baseline using only ordinary completed text turns. Confirm actual queued Scheduler/Worker execution, successful persistence against the pinned source snapshot, and Summary UI visibility. Keep this separate from automatic H4/H5.
3. In a separate read-only source review, trace advanced-load context propagation as described in 14.3. If an inconsistency is found, report the exact boundary and evidence before proposing a code/config change.
4. Resume automatic H2-H5 live acceptance only with correlated request diagnostics. Never count history compaction as summary generation, a database row without validated coverage as a successful summary, or a successful model answer as proof of cache/source invariants.

**No tests, builds, runtime changes, source edits, or configuration edits were performed for this checkpoint.** This document update records user-reported observations and previously established runtime facts only.


### 14.5 Advanced-load propagation source trace (2026-12-23, read-only)

The application source trace followed the WebUI payload through API, Manager, LifecycleController, WorkerProcess, backend command construction and managed Context validation. No source or test files were changed.

**Current branch/source evidence:**

- WebUI readModelAdvancedOptions() emits gpu, context_size and parallel_requests. The model-load action posts these values to /v1/models/load.
- API /v1/models/load validates context_size and parallel_requests and forwards them, along with gpu, to VRAMDManager.load_model().
- VRAMDManager.load_model() validates the per-load overrides without mutating global config, then forwards the explicit options to LifecycleController.load_model().
- LifecycleController.load_model() resolves the effective values and unloads a retained Worker if its context size, parallel-slot count, thread count or GPU placement policy does not match the requested load. It then passes the resolved options to prepare_model_for_inference().
- LifecycleController._load_model() creates a per-worker VRAMDConfig overlay for explicit context_size, parallel_requests and threads. It assigns this config to the Worker before WorkerProcess.start().
- LlamaCppBackend.build_command() constructs --ctx-size and --parallel from that Worker config. Thus the explicit context size and parallel-slot count are present in the new launch configuration. The backend's request-generation validation also uses its Worker config.
- The inference Manager path correctly prefers a healthy retained Worker's config for context size, parallel slots and threads when preparing a sleeping model. The managed Context session's input budget is calculated from native slot_context_capacity measurements, output limit and its safety-margin policy; it does not substitute the application-global context_size for the native capacity. A stale global config display alone is therefore not proof that the 4096 native context was ignored.

**Confirmed propagation defect: GPU offload policy after sleep/switch**

- The selected advanced-load gpu policy is used for placement selection and stored separately in LifecycleController's per-model _model_gpu_policy state.
- However, _load_model() does not apply that explicit GPU policy to the per-worker VRAMDConfig.gpu_offload; the worker config retains the application-global gpu_offload value.
- When a later inference must prepare/wake that retained Worker, VRAMDManager._execute_inference() reads runtime_config.gpu_offload from the Worker config and passes it explicitly to prepare_model_for_inference(). It does not use the separately retained per-model GPU policy.
- Therefore, when the global policy is not the permissive auto policy, a sleeping Worker loaded with a different explicit advanced GPU policy can be treated as having a different requested placement and be replaced/reloaded using the global policy. The auto case is partially masked by LifecycleController's intentional rule that an automatic request may reuse an already admitted retained placement.
- This is a real source-level mismatch in the advanced GPU-policy hand-off. It is not evidence that the explicit context_size=4096 was lost.

**Other advanced-load options reviewed:**

- context_size: explicit value is overlaid on Worker config and is reused for later sleep/wake preparation while the Worker is healthy.
- parallel_requests: explicit value is overlaid on Worker config, drives native --parallel, and is reused for later preparation.
- gpu: used for initial placement and retained separately, but not reflected in Worker config; later Manager preparation reads the global config value instead.
- threads: Lifecycle/Worker config supports a per-load override, but the current WebUI advanced-load form and API endpoint do not expose it as one of the submitted advanced options.
- Managed Context policy values (context_safety_margin_percent, retention and protected recent turns) are captured when the WorkerProcess constructs its ManagedContextSessionStore. They are global Context Management settings, not fields in the current Advanced Load form. The Context input budget itself is based on native slot measurements.

**Existing coverage gap:**

- tests/test_api_server.py::test_model_load_endpoint_forwards_advanced_runtime_options verifies that the API forwards explicit options.
- The Manager load delegation tests primarily cover the default/no-override path.
- The source review did not find a focused regression proving that a Worker loaded with a non-global GPU policy retains that policy through sleep and a later Manager-driven wake/replacement decision.
- No tests were run as part of this Git-only review.

**Disposition:** the 4096 context-size concern is not supported by the current healthy-worker load/sleep/wake source path. The advanced GPU-policy concern is confirmed. Before changing code, agree the intended persistence contract for a per-Worker GPU policy when the Worker is sleeping, needs replacement after failure, or is reloaded. The smallest next implementation step, once authorized, is a focused regression that loads with an explicit GPU policy differing from the global default, sleeps the Worker, and verifies the subsequent Manager inference preparation preserves the per-model policy. Then fix the narrowest policy hand-off and add the corresponding lifecycle/Manager tests. Do not change global defaults to mask the issue.


### 14.6 Advanced-load GPU policy fix and focused coverage (2026-12-23)

This section supersedes the proposed disposition at the end of 14.5. The user authorized implementation of the confirmed GPU-policy hand-off defect.

**Implementation:**

- LifecycleController now exposes the model-owned selected GPU policy through `get_model_gpu_policy(name)`. The policy is model runtime state, not a property inferred from the current Worker process.
- Manager inference preparation now asks LifecycleController for that policy and prefers it over `worker.config.gpu_offload` or the global default. This also applies when the old Worker is no longer healthy/available and must be recreated.
- Internal Worker teardown preserves the model's selected GPU policy so automatic replacement, retention eviction and failure recovery can reuse it.
- Explicit user unload, model unregister and full lifecycle shutdown still clear the runtime policy. This avoids turning a transient load choice into a permanent model setting.
- The global configuration is not mutated. The Worker context-size, parallel-slot and thread hand-off paths were not changed.

**Focused regression coverage added/updated:**

- `tests/test_manager_parallel_inference.py::test_inference_preparation_uses_retained_model_launch_settings` now deliberately gives the retained Worker the global GPU policy while LifecycleController retains a different advanced-load policy (`off`). It verifies that Manager passes the model-owned policy, while preserving the retained context size (4096), parallel slots and threads.
- The same test explicitly asserts that the retained 4096 context differs from the application-global context default.
- `test_inference_recreation_keeps_model_gpu_policy_after_worker_is_gone` verifies that the model-owned GPU policy is still passed when the previous Worker is no longer available.
- `tests/test_sleep_wake_lifecycle.py` now covers policy lookup without a retained Worker, preservation across internal teardown, and clearing on explicit unload.

**Context-size clarification:**

The existing Manager regression already covered a 4096 retained Worker context against the global default during sleeping-Worker preparation. The assertion that these values differ is now explicit. This is focused mocked/unit coverage of the healthy retained-Worker path, not a new live WebUI/runtime test. It does not prove that a model-specific context size survives complete Worker teardown and subsequent recreation; after the Worker is gone, Manager still obtains context size from the global config. That is a separate recovery-persistence question and was deliberately not folded into this GPU-only fix.

**Verification status:**

- Source and focused test changes are committed on `vmm-sleep-wake`.
- Tests have **not** been executed in this session. The connected Desktop Commander device was offline, and this Git-only pass did not claim a test pass.
- Next verification is limited to the two focused suites: `tests/test_manager_parallel_inference.py` and `tests/test_sleep_wake_lifecycle.py`. Do not run the full suite as part of this checkpoint.


### 14.7 Focused GPU-policy regression verification (2026-12-23)

The user ran the focused test command locally:

```bash
.venv/bin/python -m pytest tests/test_manager_parallel_inference.py tests/test_sleep_wake_lifecycle.py
```

**Result: PASS — 104 passed in 5.46s.**

This verifies the focused Manager inference-preparation/recreation and Lifecycle policy-retention/cleanup coverage added in 14.6, together with the existing tests in those two files. In particular, the retained-Worker test asserts an explicit context size of 4096 against the global default of 2048 and confirms Manager forwards the retained value during preparation.

This is unit/integration test evidence, not a live WebUI sleep/wake observation. No additional runtime test is required to close this code-fix checkpoint. The separate question of preserving model-specific context size after complete Worker teardown/recreation remains open, as recorded in 14.6.

### 14.8 Advanced-load context persistence after Worker loss (2026-12-23)

The remaining context-size gap identified in 14.6 is now addressed in source and focused regression coverage.

**Confirmed gap:**

- Manager selected context_size from a healthy retained Worker's config, but fell back to the application-global config when that Worker was gone.
- LifecycleController retained the advanced GPU policy across internal teardown, but did not retain the model's effective context size.
- Therefore, a model initially loaded with an advanced context size of 4096 could be recreated with the global context size (for example, 2048) after complete Worker teardown.

**Implementation committed on `vmm-sleep-wake`:**

- LifecycleController now retains each successfully loaded model's effective context size as model-owned runtime state.
- The value is recorded after successful Worker startup and also after a successful public load/wake operation.
- Internal Worker teardown preserves the context size for recovery and retention eviction.
- Manager inference preparation consults the model-owned context-size accessor when no healthy retained Worker config is available, rather than silently reverting to the global default.
- Explicit user unload, model unregister and full lifecycle shutdown clear the stored context size. Global configuration is not mutated.
- Existing healthy retained-Worker behavior remains unchanged: the retained Worker's launch configuration continues to be authoritative.

**Focused regression coverage added:**

- Manager recreation test now gives the model a stored context size of 4096, simulates the prior Worker being unavailable, and asserts Manager passes 4096 rather than the global 2048 default.
- Lifecycle tests verify context-size lookup without a retained Worker, preservation across internal teardown, and clearing on explicit unload.
- The prior retained-Worker test continues to assert 4096 against the global 2048 default.

**Verification status: PASS (user-run, 2026-12-23).**

- User ran:
  ```bash
  .venv/bin/python -m pytest tests/test_manager_parallel_inference.py tests/test_sleep_wake_lifecycle.py
  ```
- Result: **105 passed in 1.97s** (Python 3.14.4, pytest 9.2.0).
- This verifies the focused manager recreation and lifecycle state tests, including preservation of 4096 against the global 2048 default, plus the existing retained-Worker and explicit-cleanup coverage.
- No live model reload, runtime, or configuration test was required for this source-level regression checkpoint.

### 14.9 Historical source and active Tool-result implementation review (2026-12-23)

This review compares the current P8.5/P8.6 implementation with the user's original three-case Tool-continuation design and the correction that historical summarization must receive canonical Chat history without inference-eligibility filtering.

**Three-case Tool continuation trace:**

1. **The context fits before/after a Tool call:** Native Context validation accepts the measured stage without compaction or summary generation. Every Tool continuation is a new measured stage, so the prior stage's budget is not reused as an assumption.
2. **The Tool result creates context pressure:** Worker Context validation tries a verified cached historical summary, then progressively removes oldest eligible historical turns with a remeasurement after each revision. Once no more eligible historical turns can be removed, it attempts historical summary generation, then active Tool-result summarization. Every changed candidate is remeasured before backend continuation. Scheduler/Worker same-turn continuation remains the execution path.
3. **The active Tool result itself is too large:** The implementation already captures original completed Tool results before candidate substitution. It can generate a derived summary tied to the exact turn, call ID, Tool name and result fingerprint, replace only the model-facing Tool result content, and preserve the original result/protocol state for later stages. It can regenerate from the original result at a later stage. However, the current implementation attempts each result in one bounded summary request; it has no hierarchical/chunked/staged reduction when the result itself cannot fit the summary input budget. On failure it falls back to historical compaction and may ultimately return `context_budget_exceeded`. This is a known implementation gap, not an absent design.

**Historical-summary source mismatch found:**

- The normal inference API builds `request.context_summary_source` from `request.context_source`, which is based on inference-selected source messages.
- `ConversationDatabase.build_context_summary_source_manifest()` then further restricts that manifest to an oldest contiguous prefix of adjacent user/assistant pairs. Its coverage validator additionally requires completed assistant outcomes, linked assistant requests, alternating roles, and contiguous positions.
- The manual Summary endpoint independently calls `select_context_messages_from_snapshot()`, then rejects a source that is not one contiguous set of completed turns.
- The automatic and manual historical summary renderers include message content but omit the persisted `tool_protocol` from the actual source material. The fingerprint includes `tool_protocol`, so source freshness notices protocol changes even though the summarizer does not receive those protocol details.
- The Worker session currently reconstructs historical summary material from `original_messages` and their inference provenance. It therefore cannot summarize canonical rows that were not selected into the inference candidate.

These restrictions contradict the user's correction: the summarizer must receive the complete canonical Chat history in original order, including existing Tool-call/result protocol, partial or interrupted outcomes, and messages that normal inference selection omitted. Gaps or missing user/assistant pairs must not disqualify source material. Source tracking remains a freshness/invalidation mechanism, not a content filter.

**Important boundary:** Normal inference selection and P8.5 request-only compaction must not be globally loosened as a side effect. Historical summary source capture must become an independent canonical-history input. The summary remains a derived artifact in the separate summary table; canonical Chat rows and Tool protocol remain unchanged. The current user request and transient active Tool continuation additions remain governed by their existing request/turn handling.

**Implementation work required before claiming historical summarization is reconciled:**

- Provide the Worker summary path with a snapshot of all canonical history rows, independently of inference-selected messages, while keeping the existing pinned timeline generation and source identity.
- Build and validate a source manifest that tracks every canonical source row and dependency without complete-turn, adjacency, role-pair, or outcome eligibility filters. Freshness validation must detect edits, insertions/deletions in covered history, and attachment/document revision changes without rejecting position gaps.
- Render all canonical message content and persisted Tool protocol into summary source material, preserving ordering and structured details. Do not silently drop unsupported persisted content.
- Adapt summary application so a summary representing full canonical history can replace the corresponding model-facing historical context without requiring every source row to have appeared in, or been compacted out of, the inference-selected candidate.
- Change the manual Summary endpoint to use the same canonical-history source contract rather than the normal inference selector.
- Add regression coverage for Tool protocol, incomplete/interrupted outcomes, missing pairs, position gaps, and rows omitted from inference selection, while retaining source-freshness and publication-race checks.

**Active Tool-result follow-up:** Study bounded chunking/staged summarization separately. It must preserve the complete original result, exact Tool call/result association and ordering, and permit later re-summarization from the original. Do not introduce silent truncation or arbitrary result-size rejection as a substitute.

**Disposition:** This is a source-level investigation only. No application source or test files were changed, and no tests/builds/runtime operations were run. The three-case trace confirms that cases 1 and 2 have the intended core mechanics, case 3 has a first-pass implementation with a bounded-input gap, and historical summarization has a cross-layer canonical-source gap that must be fixed before P8.6 can be considered complete.
