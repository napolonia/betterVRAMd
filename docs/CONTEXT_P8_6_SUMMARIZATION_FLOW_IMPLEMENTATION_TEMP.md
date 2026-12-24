# P8.6 Summary and Context-Pressure Flow: Implementation Reconciliation (TEMP)

**Status:** Implemented and user-verified. This document records the behavior present in code; it supersedes the earlier proposed progressive historical-summary and active-Tool-result flow below. It is an implementation record for reconciliation into the P8.6 slice and permanent Context Management architecture, not a new design proposal.

**Branch:** `vmm-sleep-wake`

**Code reviewed:** `vramd/worker/process.py`, `vramd/worker/context_session.py`, `vramd/worker/context_policy.py`, `vramd/context/message_summary_aggregation.py`, `vramd/context/summarization.py`, conversation summary persistence and API integration, and the corresponding tests.

## 1. Implemented strategy set

P8's working compaction/summarization path consists of three strategies:

- **Strategy 0 — oldest-history trim and retry.** The prepared candidate is measured through the native inference route. If it exceeds the usable input budget, Context revises the inference candidate by removing the oldest eligible historical representation and requests a fresh native measurement. This repeats until the candidate fits or no eligible history remains. It is the fallback when summaries are unavailable or insufficient.
- **Strategy 1 — per-message summaries.** A summary is generated for the incoming current user message before inference. After inference, a summary is generated for the final completed assistant response when the response is eligible. Summaries are persisted separately from canonical messages and are reusable only when their source fingerprint is current.
- **Strategy 3 — deterministic summary aggregation.** Valid persisted historical per-message summaries are parsed and combined in code into one temporary inference-context message. Aggregation does not call the model and is not persisted as a replacement summary or canonical message.

**Strategy 2 — map/reduce:** the earlier historical-range/map/reduce summarization machinery remains in the codebase but is not enabled by the production Worker path. Per-message generation explicitly disables map/reduce. This document does not claim Strategy 2 is implemented as an active or selectable production strategy.

## 2. Strategy 1: per-message generation and persistence

### 2.1 Incoming user message

Before inference, the Worker:

1. Uses the pinned canonical source and selected-source manifest to identify exactly one current user message.
2. Checks whether a current summary already exists for that message fingerprint.
3. If no valid summary exists, makes one bounded summary-generation attempt for that message only.
4. Persists a successful summary separately from the canonical message.

It does not backfill summaries for older user or assistant messages. A failed, unavailable, or over-budget summary attempt does not alter the canonical message and does not itself prevent normal inference.

### 2.2 Final assistant response

After the native logical turn completes, the Worker may summarize the final assistant text when the response is completed and its finish reason is neither `length` nor `tool_calls`. The API persists the summary against the newly persisted canonical assistant message. The canonical assistant response remains unchanged.

### 2.3 Summary format and budget

The per-message summarizer produces the `CONTEXT`, `RETAIN`, and `OPEN` sections consumed by the deterministic aggregation parser. The prompt is role-aware for user and assistant messages.

Each summary attempt is bounded by the active chat generation `max_tokens` and the configured Context safety margin, using the same usable-input-budget calculation. The complete rendered summary request must fit. There is one attempt: no chunk splitting, map/reduce, or retry is used for an oversized individual message. If it cannot fit or generation fails, no summary is published and the canonical message remains available to normal inference and Strategy 0.

## 3. Strategy 3: temporary deterministic aggregation

When both `context.message_summaries_enabled` and `context.message_summary_aggregation_enabled` are enabled, Context looks up summaries for eligible historical messages and validates them against their canonical source fingerprints.

The aggregation parser reads the three sections from each saved summary. It creates one model-facing historical context message with this shape:

```text
CONTEXT:
#1 ...
#2 No summary available.
#3 ...

RETAIN:
#1 ...
#3 ...

OPEN:
#2 ...
#3 ...
```

The numbering follows the original historical message order. Every historical entry receives a `CONTEXT` line; a missing summary is represented there as `No summary available.` A `RETAIN` or `OPEN` line is emitted only when that summary actually has content for that section. The aggregation does not duplicate missing-summary markers into the other sections.

The aggregate replaces the corresponding individual historical messages/summaries in the inference candidate. The latest current user message remains separate and complete. Other non-represented candidate material remains governed by its existing provenance and stage rules.

Aggregation is deterministic application code. It does not invoke the model, does not create or publish another database summary, and is not stored as canonical conversation history. It is rebuilt as part of inference-context preparation.

## 4. Strategy 0: budget validation and oldest-first fallback

The complete candidate is processed through the native formatting and measurement path. Context computes the usable input budget from native slot capacity, the request's output-token limit, and the configured safety margin.

If an aggregated candidate is still over budget, Context first removes the oldest entry from the temporary aggregate, rebuilds that aggregate, and requests a fresh native measurement. This is request-time reduction of the ephemeral aggregate only; it does not delete or alter the underlying canonical message or its saved per-message summary.

If no aggregate entries remain and the candidate is still over budget, the ordinary message-granular history trim selects the oldest eligible removable historical message according to the configured history-retention policy. The candidate is revised and remeasured after each removal. The aggregate-entry removal itself is always oldest-first and is not filtered by the ordinary `protect_recent` policy; that setting governs the subsequent canonical-message trim. The current user message and protected active-turn material are not ordinary history-trim targets.

If no eligible history remains and the required candidate still exceeds the usable budget, Context returns the existing budget-exceeded outcome before inference submission.

## 5. Canonical data and lifecycle boundaries

- Canonical conversation messages remain the source of truth.
- Per-message summaries are separate derived database records associated with canonical message IDs and source fingerprints.
- Strategy 3's aggregate exists only in the inference candidate. It is neither written to the conversation database nor used to replace individual summary records.
- Strategy 0 changes only the candidate supplied for the current inference stage.
- A later stage must continue from the prior stage's prepared candidate and provenance; it does not resend the original canonical candidate as though no prior stage transformation occurred.
- Summary lookup, substitution, aggregation, acceptance, and trimming have distinct Context diagnostics.

## 6. Configuration and activation

The relevant settings in `[context]` are:

- `message_summaries_enabled`: master switch for per-message summary generation, lookup/use, and persistence integration.
- `message_summary_aggregation_enabled`: enables Strategy 3 and requires per-message summaries to be enabled.
- `safety_margin_percent`: input headroom applied when calculating the usable budget.
- `history_retention` and `protected_recent_turns`: govern ordinary eligible-message trimming.

The repository template defaults both summary switches to `false`. Managed Context budgeting is independently configured by `management_mode`. The production Worker disables the legacy historical-range/active-Tool summarization path; this must not be confused with the per-message Strategy 1 path.

## 7. Verification and acceptance evidence

User-run verification on 2026-12-24:

- Focused Context/Worker/configuration tests: **77 passed**.
- Full Python suite: **2,790 passed in 275.92s**.
- Live model testing confirmed the Strategy 1 + Strategy 3 + Strategy 0 flow works.

The live summary viewer showed persisted per-message summaries, including the expected missing summary when a single source message could not fit the bounded summary-generation request. The original canonical message remained intact. The assistant's short final response was summarized and persisted successfully. Subsequent story turns produced saved user and assistant summaries and exercised the aggregation path.

The live test also exposed future quality work: some summaries are repetitive or describe missing information, and the model did not reliably interpret the aggregate's `#n` references. This is a summary-template/inference-presentation refinement, not a blocker to the implemented compaction and summarization flow. No template or code change is included in this P8 closeout.

## 8. Deferred or inactive behavior

The following must not be described as implemented active behavior:

- Strategy 2 map/reduce is not enabled in the production Worker path.
- Historical user/assistant summary backfill is not performed.
- Oversized individual messages are not split into chunks for summary generation.
- Strategy 3 does not generate a global model-written chat summary; it only aggregates existing per-message summaries.
- The aggregate is not persisted.
- The model's reliable interpretation of message ordinals and summary content is not guaranteed by the current template.

## 9. Reconciliation and retirement

This TEMP implementation record is to be reconciled into [P8.6 Context Summarization (TEMP)](CONTEXT_P8_6_SUMMARIZATION_SLICE_TEMP.md), then into [Context Management Architecture](CONTEXT_MANAGEMENT_ARCHITECTURE.md). The verified implementation and acceptance record is now reconciled into both documents; this execution-plan document is superseded and can be retired during TEMP-file cleanup. Do not copy its earlier proposed progressive historical-summary or active-Tool-result flow into permanent architecture as though it shipped.
