# P8.6 Context Summarization (TEMP)

**Status:** DESIGN RECONCILIATION DRAFT. The shared summary contract and active Tool-result lifecycle are defined by the main Context Management Architecture. This slice translates those decisions into a bounded implementation plan; it does not authorize implementation until reviewed.

**Branch:** `vmm-sleep-wake`

**Architecture:** [Context Management Architecture (TEMP)](CONTEXT_MANAGEMENT_ARCHITECTURE_TEMP.md)

**Foundation:** [P8.5 Context Budgeting and Request-Only Compaction](CONTEXT_P8_5_BUDGETING_COMPACTION_SLICE_TEMP.md)

## 1. Purpose

Define the next Context Management capability: bounded, provenance-aware summarization as a shared reduction mechanism for context that cannot fit in its original form.

The same agreed summary contract applies to both:

1. **Completed historical Chat turns**, which may be represented by summaries during preparation of a later inference request.
2. **Tool results accumulated in the active assistant turn**, which may be represented by summaries when a Tool-resumed inference stage cannot fit while preserving the active exchange verbatim.

These are different source lifecycles, not different reduction strategies. Do not design a separate Tool-result truncation or reduction contract. Tool-result reduction uses a summary.

This is a design checkpoint only. It records the scope and decisions that must be resolved before implementation is planned.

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

The full-result retrieval behavior is an explicit design dependency: if a later stage needs details omitted from the summary, the architecture must define how those details can be recovered without corrupting or restarting the active Tool protocol. Do not assume a model-facing reference is useful unless the application has a defined retrieval path.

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

The exact ordering between historical summary generation and active Tool-result summary generation must be confirmed against the pinned-snapshot and summary-budget constraints. It must not be resolved by arbitrary truncation or by weakening active protocol preservation.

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

This document is a slice-level implementation plan derived from the settled main Context Management Architecture. Review should focus on whether the proposed implementation boundaries and acceptance tests faithfully implement those decisions. Do not reopen the shared summary contract or introduce a separate Tool-result reduction/retrieval strategy.

Once the slice boundaries and tests are reviewed, implementation can proceed as a narrowly scoped follow-up. No production code, configuration, tests, or runtime behavior are changed by this document update.
