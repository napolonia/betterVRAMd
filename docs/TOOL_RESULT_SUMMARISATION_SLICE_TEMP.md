# Tool-result Summarisation — Slice Plan (TEMP)

**Branch:** `vmm-sleep-wake`  
**Status:** Planning only. No implementation is authorised until the first slice is reviewed and agreed.

## Goal

Resume the existing Tool-result summarisation work. The summarisation path was previously developed in part, then deliberately disabled while text-first/context work and other priorities were completed. Reuse and verify that work rather than creating a parallel pipeline.

The feature must allow each Tool to opt into Tool-result summarisation, with the effective preference controlled through Toolbox settings. When enabled, a completed Tool result may be represented by a derived summary in the model's inference context when needed to satisfy the context budget.

## Decisions and requirements

- A Tool may declare the boolean `summary_enabled` setting in its manifest.
- If a Tool's manifest does not declare `summary_enabled`, its Toolbox default is **disabled**.
- A manifest declaration supplies the Tool's default; Toolbox must allow the user to override it per Tool.
- The setting belongs in **Menu → Toolbox → Settings → the list of Tools → that Tool's settings**. It is not a global setting and must not be placed in Chat Configure.
- Keep this preference distinct from Tool enabled/disabled state, auto-start preferences, and ordinary Tool configuration.
- Preserve the original Tool call and result in canonical conversation history. A summary is derived data and must never overwrite or replace the canonical source.
- When summarisation is disabled for a Tool, do not generate or substitute a summary for its results.
- Reuse the existing active Tool-result summary machinery where it is correct. Verify its contracts and current dormant/disabled state before activating it.
- Keep Tool-result summarisation separate from final assistant-response summarisation (Dedicated Summary / Strategy 3).
- Toolbox owns the per-Tool preference and exposes its effective value. The Worker/Context Management owns deciding when and how to summarise a result. Toolbox does not prepare model context.
- Do not silently drop or truncate protected Tool exchanges to make a request fit.

## Tasklist and implementation slices

### Slice 0 — Reconcile existing work (inspection only)

- [ ] Inspect the current branch implementation, tests, and documentation for the previously built active Tool-result summarisation path.
- [ ] Identify exactly what was implemented before it was disabled, why it is disabled, and which paths are currently production-wired.
- [ ] Trace how a completed Tool result reaches the Worker and how Context Management rebuilds the next inference candidate after a Tool result.
- [ ] Verify existing source identity/fingerprint, summary artifact validation, persistence/cache behaviour, and candidate provenance.
- [ ] Identify the existing Toolbox per-Tool settings persistence and Settings UI extension points.
- [ ] Record reusable code, gaps, stale tests, and any design conflicts. Do not change code in this slice.

### Slice 1 — Manifest default and per-Tool Toolbox setting

- [ ] Add optional boolean `summary_enabled` to Tool component manifest validation and normalized manifest data.
- [ ] Treat an omitted field as `false`; reject invalid non-boolean values.
- [ ] Surface the manifest default and effective value through the Toolbox Tool data/API contract.
- [ ] Add a per-Tool setting under **Menu → Toolbox → Settings → [Tool] settings**.
- [ ] Persist the user's override per plugin/component identity, separately from Tool activation, auto-start, and ordinary Tool configuration.
- [ ] Define and test precedence: explicit user override wins; otherwise use the manifest value; if the manifest field is absent, use `false`.
- [ ] Ensure existing Tools without the field remain disabled by default and existing Toolbox preferences migrate/continue safely.
- [ ] Add focused manifest, persistence/API, and UI tests.
- [ ] Review and verify Slice 1 before authorising Slice 2.

### Slice 2 — Worker effective-setting integration

- [ ] Pass or expose the effective per-Tool `summary_enabled` preference to the Worker/Context Management path for each completed Tool call.
- [ ] Gate active Tool-result summary generation per originating Tool, rather than relying only on a global summarisation switch.
- [ ] Ensure disabled Tools never trigger summary generation or summary substitution.
- [ ] Ensure enabled Tools can use the existing active Tool-result summary path.
- [ ] Preserve call IDs, Tool names, exact source identity, original result content, canonical history, and candidate provenance.
- [ ] Add focused tests for enabled, disabled, absent-manifest-setting, and mixed enabled/disabled Tools in one turn.
- [ ] Verify summary cache reuse is tied to the exact completed Tool result and cannot be reused for a different result.
- [ ] Review and verify Slice 2 before authorising Slice 3.

### Slice 3 — Context-budget fallback and inference candidate behaviour

- [ ] Confirm the intended trigger for Tool-result summarisation against the existing implementation: use it as a context-budget reduction path, not an unconditional extra summary step unless separately agreed.
- [ ] When the next inference candidate exceeds its usable context budget, select eligible completed Tool results whose effective setting is enabled.
- [ ] Generate or reuse valid summaries and substitute only the derived representation in the temporary inference candidate.
- [ ] Keep the original Tool results intact in canonical conversation history and available for later reconstruction/audit.
- [ ] If no eligible summary can be produced or the candidate still exceeds budget, retain the existing explicit budget-failure behaviour; do not silently discard protected content.
- [ ] Verify ordering and interactions with existing trimming, message summaries, aggregation, historical summaries, and Dedicated Summary.
- [ ] Add focused tests for oversized results, mixed Tool preferences, generation failure, cache hit, stale cache/source mismatch, and still-over-budget outcomes.
- [ ] Review and verify Slice 3 before considering the feature complete.

### Slice 4 — End-to-end verification and documentation

- [ ] Exercise a complete chat turn with an enabled Tool and a large result.
- [ ] Exercise a Tool with no manifest declaration and verify it remains disabled by default.
- [ ] Exercise a user override in Toolbox Settings and verify it survives restart.
- [ ] Verify the original Tool call/result remain unchanged in persisted canonical history.
- [ ] Verify the model receives the summary representation only when the effective setting and context-budget conditions permit it.
- [ ] Verify final assistant-response summarisation remains independent.
- [ ] Run targeted tests first, then the agreed broader test set.
- [ ] Reconcile permanent architecture/design documentation and remove this temporary slice document only when its decisions and results have been transferred.

## Explicit non-goals

- Do not change Tool execution, approval, activation, or auto-start semantics.
- Do not move context preparation or summarisation responsibility into Toolbox.
- Do not replace canonical Tool results with summaries in conversation storage.
- Do not couple this feature to final assistant-response summarisation.
- Do not introduce unconditional summarisation of every Tool result without a separate decision.
- Do not implement any slice before its scope and acceptance criteria have been discussed and agreed.

## Current implementation note

The branch review found dormant active Tool-result summarisation infrastructure in `vramd/worker/context_session.py` and `vramd/context/summarization.py`. In particular, active Tool-result source identity/material helpers and candidate-generation flow already exist, while the production session store is currently constructed with summarisation disabled. Slice 0 must verify the complete current call path and tests before deciding what can be reused. This note is an inspection lead, not an assertion that the existing implementation is complete or correct.

## Working rule

Discuss and agree on one slice at a time. This document is a task plan, not implementation authorisation.
