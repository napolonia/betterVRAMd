# P8.6 Summary and Context-Pressure Flow Implementation Plan (TEMP)

**Status:** Implementation plan for review and execution. This document records the agreed 1.1 / 1.2 / 2 / 3 / 4 flow. It does not claim these changes are implemented.

**Branch:** `vmm-sleep-wake`

**Parent slice to resume:** [P8.6 Context Summarization (TEMP)](CONTEXT_P8_6_SUMMARIZATION_SLICE_TEMP.md)

**Architecture reference:** [Context Management Architecture (TEMP)](CONTEXT_MANAGEMENT_ARCHITECTURE_TEMP.md), especially Sections 6.3.1, 6.3.2, 6.4, 6.5 and 6.7.

---

## 1. Context decision and first compaction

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
4. If no valid summary exists, or the candidate still exceeds budget, identify the oldest historical range that should be compacted first. Preserve the recent tail, current request, required instructions and active-turn protocol.

The summary source must be the canonical history snapshot, not the inference-selected or already-pruned message list. Source manifests establish identity, ordering, freshness and invalidation; they must not decide which persisted history rows the summarizer is allowed to see.

---

## 2. If it is still too large: extend oldest-first coverage

If applying the available summary does not bring the candidate within budget:

1. Extend the historical range being compacted from the oldest end, moving progressively toward newer history.
2. Keep the newest history outside the covered range verbatim for as long as the budget allows.
3. Rebuild the summary from the original canonical source rows for the expanded range. Do not recursively summarize a prior summary when the canonical source is available.
4. Rebuild and remeasure the complete inference candidate after substitution.

**History pruning is a separate fallback representation, not a database operation.** If summary generation or validation is unavailable or fails, the established request-only fallback may omit the oldest eligible historical material from this inference candidate, one coherent unit at a time, remeasuring after each revision. It must never delete, rewrite or shorten canonical Chat history.

The summarizer itself receives the canonical persisted history in its original order, including messages and protocol material that normal inference selection may have omitted. Do not reject or filter source rows because of role-pair adjacency, missing assistant pairs, gaps in inference-selected positions, Tool calls/results/continuations, or failed/interrupted outcomes. Preserve what exists and its ordering; the summarizer must not invent missing information.

---

## 3. Compaction must reach a usable representation

The selected historical source range is reduced under the shared summary contract.

- Preserve facts, decisions, corrections, constraints, identifiers, chronology, uncertainty and unresolved work.
- Include persisted Tool protocol information as source material, not only visible message text.
- Keep exact source identity and fingerprints for freshness/invalidation.
- If the selected canonical source range is too large for one bounded summary request, split it into ordered chunks at safe source boundaries and combine the chunk summaries hierarchically. Chunking is a bounded-input technique, not a reason to omit source material.
- Rebuild from canonical source when extending or refreshing coverage.
- Validate the resulting summary before it can replace its covered source range.
- Never silently truncate source text or structured Tool payloads.

After each completed summary/revision, substitute it for exactly the source range it represents, rebuild the full native request, and obtain fresh measurements. Repeat with a progressively larger oldest-first range only while context pressure remains.

---

## 4. Fit, persist and infer

When the resulting candidate fits the usable budget and passes native validation:

1. Persist the validated summary and its source manifest as derived conversation-scoped state.
2. Use the summary in the model-facing context instead of the complete original history range it covers.
3. Keep all original canonical messages and Tool results unchanged and available.
4. Submit the prepared inference through the normal Scheduler/Worker path.
5. On later requests, reuse the saved summary only while its manifest remains valid for the authoritative canonical snapshot. If stale or unverifiable, rebuild from canonical history when context pressure requires it.
6. If summary work cannot produce a valid fitting candidate, use request-only oldest-first pruning as the fallback. If mandatory instructions, the current request or active-turn state still cannot fit, fail before inference submission.

A successful summary is not a new canonical Chat message and does not replace the conversation record. It is a derived representation of an exact source range.

---

## 5. Active Tool-result continuation

The same pressure decision and summary contract apply after every Tool result, with the active-turn lifecycle kept distinct from historical summary coverage.

- Rebuild and re-budget the full resumed candidate after each Tool result.
- Keep the active Tool call/result protocol, call IDs, Tool identity, status, ordering and association intact.
- If a completed active Tool result is the remaining source of pressure, summarize its original complete result for the model-facing continuation. Preserve the original result in its owning execution/turn state.
- If the active result is too large for one bounded summary input, use ordered chunking and hierarchical reduction from the original result. Do not silently truncate it.
- Rebuild and remeasure through the native route after substitution.
- Keep the transient summary associated with the same pending logical assistant turn. It does not become historical Chat summary coverage until the turn is completed and persisted.
- Continue the same logical inference through Scheduler and the already-selected Worker. No separate model load/wake path is introduced.

---

## 6. Non-negotiable invariants

- Canonical Chat history is authoritative and immutable under context preparation.
- Summary source is canonical history, not inference-filtered messages.
- Source manifests track freshness and provenance; they are not content filters.
- Summary generation is demand-driven. If the prepared request fits, do no summary work.
- Compaction means substituting a validated derived summary for an exact source range. Request-only pruning means omitting old material from one inference candidate. Keep these operations distinct.
- Any pruning is oldest-first and affects only the model-facing candidate.
- Preserve the recent tail, current request, required instructions and active Tool state.
- Preserve original Tool results and protocol identity.
- Rebuild and remeasure the entire native request after every candidate change.
- Summary generation uses the already-awake selected Worker model and remains inside the normal Scheduler/Worker lifecycle.
- No arbitrary truncation, destructive history edits, background summary maintenance or separate summarization service.

---

## 7. Implementation checkpoints and acceptance

Implement in small, reviewable checkpoints, then return to the original P8.6 slice.

1. **Budget gate (1.1 / 1.2):** prove no summary work occurs when the full prepared candidate fits; prove pressure enters the reduction path.
2. **Canonical historical source:** pass the complete ordered canonical snapshot, including persisted Tool protocol, to summary generation; remove inference-selection and completed-pair coverage as summary-source filters. Keep source tracking for freshness only.
3. **Oldest-first range expansion and hierarchical compaction (2 / 3):** summarize the oldest required range from canonical source, expand toward newer history only when still over budget, and support bounded chunk/merge when one summary input is too large.
4. **Validated substitution, persistence and inference (4):** replace exactly covered source material in the model-facing candidate, persist summary plus manifest, reprocess and remeasure natively, then submit through Scheduler/Worker. Verify stale-summary rebuild and request-only pruning fallback.
5. **Active Tool-result continuation:** apply the same bounded summary contract to oversized completed Tool results while preserving the original result and active protocol through same-turn resume.

For each checkpoint: inspect the current path before changing it, make the smallest coherent change, add focused tests, review the diff, and record user-run test results. Do not run broad tests or alter unrelated lifecycle behavior as part of this slice.

---

## 8. Relationship to the original P8.6 slice

This document is a focused execution aid, not a replacement architecture or a new source of truth. Once these checkpoints are implemented and reconciled, fold any durable clarifications into the main Context Management Architecture and the original P8.6 slice, then retire this TEMP document.
