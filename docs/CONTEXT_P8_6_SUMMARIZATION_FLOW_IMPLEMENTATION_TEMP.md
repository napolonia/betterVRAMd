# P8.6 Summary and Context-Pressure Flow Implementation Plan (TEMP)

**Status:** Step 1, Historical source correction, is implemented and its focused Python and native IPC checks have passed. Steps 2–4 remain pending. This document records the agreed 1.1 / 1.2 context-pressure decision and the remaining implementation work.

**Branch:** `vmm-sleep-wake`

**Parent slice to resume:** [P8.6 Context Summarization (TEMP)](CONTEXT_P8_6_SUMMARIZATION_SLICE_TEMP.md)

**Architecture reference:** [Context Management Architecture (TEMP)](CONTEXT_MANAGEMENT_ARCHITECTURE_TEMP.md), especially Sections 6.3.1, 6.3.2, 6.4, 6.5 and 6.7.

---

## 1. Context decision

### 1.1 — The prepared history fits

1. Build the complete candidate for the current inference stage.
2. Run the normal model-native formatting, multimodal processing and measurement path.
3. Compare the measured candidate with the usable input budget.

**If it fits:**
- Submit it for inference.
- Do not generate, refresh or fetch a summary merely for maintenance.
- Do not prune history.
- Continue through the normal Scheduler → Worker → inference lifecycle.

A Chat whose full prepared history fits must not incur summary work.

### 1.2 — The prepared history exceeds the usable context

Context pressure is now real. Begin reduction without changing canonical Chat history.

1. Check for an existing saved summary whose source manifest proves it is valid for the pinned canonical snapshot.
2. If valid, substitute that summary for exactly the historical source range it covers in the model-facing candidate. Keep uncovered/recent history and current-turn material intact.
3. Rebuild the complete candidate through the native route and measure it again.
4. If no valid summary exists, or the candidate still exceeds budget, proceed with the historical source and summary-application work below. Start with the oldest history and preserve the recent tail, current request, required instructions and active-turn protocol.

The summary source must be the canonical history snapshot, not the inference-selected or already-pruned message list. Source manifests establish identity, ordering, freshness and invalidation; they must not decide which persisted history rows the summarizer is allowed to see.

---

## 2. Recommended implementation order

The implementation should follow these four steps in order. This is the intended work sequence for the next checkpoints, not a reordering of the broader P8.6 architecture.

### 1. Historical source correction

- Build an independent snapshot from the complete canonical conversation history.
- Build a complete source manifest for that snapshot, preserving source identity, order, content fingerprints and relevant dependency revisions.
- Deliver the full source content and persisted Tool protocol to the summarizer.
- Do not derive summary input from inference-selected messages or pre-filtered user/assistant pairs.
- Do not reject or omit persisted rows because of role-pair adjacency, missing assistant pairs, gaps, Tool calls/results/continuations, or failed/interrupted outcomes.
- Preserve everything that exists and its ordering. The summarizer interprets the source and must not invent missing information.
- Use the manifest for provenance, freshness and invalidation only. It must not act as a content filter.

**Acceptance: PASS.** Focused checks verified the complete canonical source contract, including Tool protocol and irregular/incomplete historical rows outside the ordinary inference candidate.

Recorded user-run results:
- `.venv/bin/python -m pytest tests/test_context_source_manifest.py tests/test_context_summarization.py`: 26 passed.
- `.venv/bin/python -m pytest tests/test_conversation_database.py -k canonical_history_summary_source`: 2 passed.
- `.venv/bin/python -m pytest tests/test_context_session.py`: 19 passed.
- `.venv/bin/python -m pytest tests/test_conversation_api.py -k queued_context_refresh_applies_manual_image_override`: 1 passed.
- `.venv/bin/python -m pytest tests/test_conversation_database.py -k canonical_history_summary_manifest`: 1 passed.
- `.venv/bin/python -m pytest tests/test_conversation_api.py -k "queued_context_refresh_applies_manual_image_override or queued_context_preparation_pins_summary_prefix_and_protects_recent_tail"`: 2 passed.
- `cmake --build build-cuda --target test-server-ipc -j2 && ctest --test-dir build-cuda -R '^test-server-ipc

### 2. Summary application

- Apply a validated derived summary to the appropriate model-facing historical range.
- Replace exactly the source range represented by that summary, retaining uncovered/recent history and mandatory current-turn material.
- Keep canonical Chat messages and original Tool results unchanged.
- Rebuild the complete candidate through native formatting, multimodal processing and measurement after substitution.
- If the candidate remains over budget, expand the summarized range from the oldest end toward newer history and rebuild the summary from canonical source, not from a prior summary when the original source is available.
- If summary generation or validation cannot produce a usable candidate, retain the established request-only oldest-first pruning fallback. Pruning may omit material from this inference candidate only; it must never mutate canonical records.
- Persist a validated summary and its manifest as derived conversation-scoped state, and reuse it only while its manifest remains valid.

**Acceptance:** focused tests prove exact-range substitution, unchanged canonical records, fresh native remeasurement, oldest-first expansion, stale-summary invalidation/rebuild, and safe request-only fallback.

### 3. Manual Summary

- Route the manual Summary feature through exactly the same canonical source snapshot, complete manifest, full content and Tool-protocol contract established in step 1.
- Do not retain a separate manual-summary selector or a special completed-pair/contiguous-turn eligibility gate.
- Keep manual Summary's user-triggered behavior and result handling, but share the same source construction and provenance validation used by automatic historical summarization.
- A manual request must not silently summarize only the subset selected for ordinary inference.

**Acceptance:** focused tests prove manual Summary receives the same complete canonical source contract as automatic summary generation, including irregular history and persisted Tool protocol.

### 4. Oversized Tool results

- Investigate and implement hierarchical/staged summarisation for a completed Tool result that is too large for one bounded summary request.
- Split the original result into ordered, bounded chunks and combine their summaries in stages as needed.
- Preserve the original complete Tool result and its execution ownership. Never truncate or overwrite it.
- Preserve Tool identity, call ID, result association, status, ordering and active protocol structure throughout the pending assistant turn.
- Allow later stages to re-summarise from the original result when more detail is needed. Do not treat an earlier derived summary as the only surviving source.
- Rebuild and remeasure the full resumed candidate through the native route after each substitution.
- Keep this summary transient to the active logical turn; it becomes eligible for historical summary lifecycle only after the turn completes and is persisted.
- Continue through the same Scheduler and already-selected Worker. Do not introduce a separate model load/wake path.

**Acceptance:** focused tests prove staged reduction of oversized results, source fidelity and ordering, preservation of original results and protocol identity, later re-summarisation from the original, and successful same-turn continuation.

---

## 3. Shared invariants and reduction behavior

- Canonical Chat history is authoritative and immutable under context preparation.
- Summary source is canonical history, not inference-filtered messages.
- Source manifests track freshness and provenance; they are not content filters.
- Summary generation is demand-driven. If the prepared request fits, do no summary work.
- Compaction means substituting a validated derived summary for an exact source range. Request-only pruning means omitting old material from one inference candidate. Keep these operations distinct.
- Any request-only pruning is oldest-first and affects only the model-facing candidate.
- Preserve the recent tail, current request, required instructions and active Tool state.
- Preserve original Tool results and protocol identity.
- Rebuild and remeasure the entire native request after every candidate change.
- Summary generation uses the already-awake selected Worker model and remains inside the normal Scheduler/Worker lifecycle.
- If mandatory instructions, the current request or active-turn state still cannot fit after safe reduction, fail before inference submission.
- No arbitrary truncation, destructive history edits, background summary maintenance or separate summarization service.

---

## 4. Execution discipline

Implement the four steps above as small, reviewable checkpoints, in order. For each step:

1. Inspect the current implementation path before changing it.
2. Make the smallest coherent change for that step.
3. Add focused tests for its acceptance criteria.
4. Review the diff and preserve unrelated working behavior.
5. Have the user run the targeted tests and record the results before proceeding.

Do not run broad tests or alter unrelated lifecycle behavior as part of this work.

---

## 5. Relationship to the original P8.6 slice

This document is a focused execution aid, not a replacement architecture or a new source of truth. Once these four steps are implemented and reconciled, fold durable clarifications and verified results into the main Context Management Architecture and the original P8.6 slice, then retire this TEMP document.
 --output-on-failure`: native IPC test passed, 1/1.

These are targeted checks, not a full-suite result.

### 2. Summary application

- Apply a validated derived summary to the appropriate model-facing historical range.
- Replace exactly the source range represented by that summary, retaining uncovered/recent history and mandatory current-turn material.
- Keep canonical Chat messages and original Tool results unchanged.
- Rebuild the complete candidate through native formatting, multimodal processing and measurement after substitution.
- If the candidate remains over budget, expand the summarized range from the oldest end toward newer history and rebuild the summary from canonical source, not from a prior summary when the original source is available.
- If summary generation or validation cannot produce a usable candidate, retain the established request-only oldest-first pruning fallback. Pruning may omit material from this inference candidate only; it must never mutate canonical records.
- Persist a validated summary and its manifest as derived conversation-scoped state, and reuse it only while its manifest remains valid.

**Acceptance:** focused tests prove exact-range substitution, unchanged canonical records, fresh native remeasurement, oldest-first expansion, stale-summary invalidation/rebuild, and safe request-only fallback.

### 3. Manual Summary

- Route the manual Summary feature through exactly the same canonical source snapshot, complete manifest, full content and Tool-protocol contract established in step 1.
- Do not retain a separate manual-summary selector or a special completed-pair/contiguous-turn eligibility gate.
- Keep manual Summary's user-triggered behavior and result handling, but share the same source construction and provenance validation used by automatic historical summarization.
- A manual request must not silently summarize only the subset selected for ordinary inference.

**Acceptance:** focused tests prove manual Summary receives the same complete canonical source contract as automatic summary generation, including irregular history and persisted Tool protocol.

### 4. Oversized Tool results

- Investigate and implement hierarchical/staged summarisation for a completed Tool result that is too large for one bounded summary request.
- Split the original result into ordered, bounded chunks and combine their summaries in stages as needed.
- Preserve the original complete Tool result and its execution ownership. Never truncate or overwrite it.
- Preserve Tool identity, call ID, result association, status, ordering and active protocol structure throughout the pending assistant turn.
- Allow later stages to re-summarise from the original result when more detail is needed. Do not treat an earlier derived summary as the only surviving source.
- Rebuild and remeasure the full resumed candidate through the native route after each substitution.
- Keep this summary transient to the active logical turn; it becomes eligible for historical summary lifecycle only after the turn completes and is persisted.
- Continue through the same Scheduler and already-selected Worker. Do not introduce a separate model load/wake path.

**Acceptance:** focused tests prove staged reduction of oversized results, source fidelity and ordering, preservation of original results and protocol identity, later re-summarisation from the original, and successful same-turn continuation.

---

## 3. Shared invariants and reduction behavior

- Canonical Chat history is authoritative and immutable under context preparation.
- Summary source is canonical history, not inference-filtered messages.
- Source manifests track freshness and provenance; they are not content filters.
- Summary generation is demand-driven. If the prepared request fits, do no summary work.
- Compaction means substituting a validated derived summary for an exact source range. Request-only pruning means omitting old material from one inference candidate. Keep these operations distinct.
- Any request-only pruning is oldest-first and affects only the model-facing candidate.
- Preserve the recent tail, current request, required instructions and active Tool state.
- Preserve original Tool results and protocol identity.
- Rebuild and remeasure the entire native request after every candidate change.
- Summary generation uses the already-awake selected Worker model and remains inside the normal Scheduler/Worker lifecycle.
- If mandatory instructions, the current request or active-turn state still cannot fit after safe reduction, fail before inference submission.
- No arbitrary truncation, destructive history edits, background summary maintenance or separate summarization service.

---

## 4. Execution discipline

Implement the four steps above as small, reviewable checkpoints, in order. For each step:

1. Inspect the current implementation path before changing it.
2. Make the smallest coherent change for that step.
3. Add focused tests for its acceptance criteria.
4. Review the diff and preserve unrelated working behavior.
5. Have the user run the targeted tests and record the results before proceeding.

Do not run broad tests or alter unrelated lifecycle behavior as part of this work.

---

## 5. Relationship to the original P8.6 slice

This document is a focused execution aid, not a replacement architecture or a new source of truth. Once these four steps are implemented and reconciled, fold durable clarifications and verified results into the main Context Management Architecture and the original P8.6 slice, then retire this TEMP document.
