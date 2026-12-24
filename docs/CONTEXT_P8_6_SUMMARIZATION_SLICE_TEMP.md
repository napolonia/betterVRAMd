# P8.6 Context Summarization (TEMP)

**Status:** Implemented and user-verified. This slice is reconciled to the code present on `vmm-sleep-wake`. The earlier shared historical-range/active-Tool-result summarization proposal below has been superseded; it must not be treated as shipped behavior.

**Architecture:** [Context Management Architecture (TEMP)](CONTEXT_MANAGEMENT_ARCHITECTURE.md)

**Implementation record:** [P8.6 Summary and Context-Pressure Flow: Implementation Reconciliation (TEMP)](CONTEXT_P8_6_SUMMARIZATION_FLOW_IMPLEMENTATION_TEMP.md)

## 1. Delivered scope

P8.6 delivers per-message summary generation and persistence (Strategy 1), plus deterministic aggregation of available historical per-message summaries into a temporary inference-context message (Strategy 3). It builds on P8.5's native per-stage budget validation and oldest-first request-only history trimming (Strategy 0).

The implementation does not generate a model-written global chat summary. It does not summarize historical ranges on demand, backfill older messages, or summarize active Tool results in the production Worker path.

## 2. Strategy 1 — per-message summaries

### 2.1 Incoming user message

- Before inference, the Worker identifies exactly one incoming current user message from the selected-source manifest.
- It checks for a persisted summary matching that canonical message's source fingerprint.
- If none is available, it makes one bounded summary-generation attempt for that message.
- It does not generate summaries for older historical messages as backfill.
- A failed or over-budget attempt does not change the canonical message and does not block ordinary inference by itself.

### 2.2 Final assistant response

- After the native logical turn completes, the Worker may summarize the final assistant text when the response status is completed and the finish reason is neither `length` nor `tool_calls`.
- The API persists that summary against the canonical assistant message after the assistant message is appended.
- The canonical assistant content remains unchanged.

### 2.3 Generation contract

- User and assistant messages use role-aware per-message prompts.
- The summary output has `CONTEXT`, `RETAIN`, and `OPEN` sections. The aggregation parser requires a non-empty `CONTEXT` section; `RETAIN` and `OPEN` may be absent or empty.
- The complete rendered summary request must fit its own bounded input budget. The output reserve comes from the active chat's `max_tokens`; the configured Context safety margin is applied using the normal usable-input-budget calculation.
- One summary attempt is made. There is no chunk splitting, retry, or map/reduce for an oversized individual message.
- If generation fails or the complete summary request does not fit, no summary is published. The original canonical message remains authoritative.

## 3. Strategy 3 — deterministic aggregation

When both per-message summaries and aggregation are enabled:

1. Context checks eligible historical messages for persisted summaries.
2. A summary is accepted only when its source fingerprint matches the canonical message.
3. Each summary is parsed into its `CONTEXT`, `RETAIN`, and `OPEN` sections.
4. The entries are aggregated in original historical message order into one temporary inference-context message.

The aggregate format is:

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

Every represented historical message receives a numbered `CONTEXT` entry. If its summary is missing or invalid, that entry says `No summary available.` `RETAIN` and `OPEN` contain numbered entries only when the corresponding summary section has content. Missing-summary placeholders are not duplicated into those sections.

The aggregate replaces the represented individual historical messages/summaries in the inference candidate. The current user message remains separate and complete. Aggregation is application code: it makes no model call and creates no database record. It is not a canonical message or a persisted global summary.

## 4. Strategy 0 — native budget validation and oldest-first fallback

Every candidate is formatted and measured through the native inference route. The usable input budget accounts for native context capacity, the request's output-token limit, and the configured safety margin.

If the aggregate still exceeds the usable budget, Context removes its oldest numbered entry, rebuilds the temporary aggregate, and requests a fresh native measurement. This aggregate-entry removal is always oldest-first and is not filtered by the ordinary `protect_recent` policy; that setting governs subsequent canonical-message trimming. This changes only the inference candidate; canonical messages and saved per-message summaries remain untouched.

If the aggregate has been exhausted and the candidate still does not fit, the ordinary history-trim policy removes the oldest eligible historical message from the candidate and remeasures. The current user message and protected active-turn material are not ordinary history-trim targets. If no eligible history remains and the required candidate is still too large, Context rejects it before inference submission.

## 5. Canonical state, persistence, and stage continuation

- Canonical conversation history is authoritative and is not rewritten by summary generation, aggregation, or request-time trimming.
- Individual summaries are separate persisted derived records associated with canonical message IDs and source fingerprints.
- Strategy 3's aggregate is ephemeral and exists only in the prepared inference candidate.
- A resumed Context stage continues from the exact candidate and provenance produced by the preceding stage. It does not restart from the original candidate after a transformation.
- Diagnostics distinguish per-message lookup, hits/misses, substitution, aggregation, inference-context acceptance, and oldest-first removal.

## 6. Configuration and activation

The relevant settings are under `[context]`:

- `message_summaries_enabled` is the master switch for the per-message summary strategy.
- `message_summary_aggregation_enabled` enables Strategy 3 and requires `message_summaries_enabled`.
- `safety_margin_percent` controls input headroom.
- `history_retention` and `protected_recent_turns` govern ordinary eligible-message trimming.

The repository template defaults both summary switches to `false`. Summary strategies require managed Context mode. The production Worker disables the legacy historical-range and active-Tool summarization path.

## 7. Strategy 2 and other non-delivered proposals

Strategy 2 (map/reduce) remains in the codebase but is not enabled by the production Worker path. Per-message generation explicitly disables map/reduce.

The following earlier P8.6 proposals are not part of the delivered production flow and must not be represented as implemented:

- Progressive summarization of growing canonical-history ranges.
- Historical summary backfill for older messages.
- Hierarchical/chunked summarization of oversized messages or Tool results.
- Active Tool-result summarization and later-stage re-summarization.
- A model-generated global conversation summary.
- Persistence of the Strategy 3 aggregate.

## 8. Verification and live acceptance

User-run verification on 2026-12-24:

- Focused Context/Worker/configuration tests: **77 passed**.
- Full Python suite: **2,790 passed in 275.92s**.
- Live model testing confirmed that Strategies 1 + 3 + 0 work together.

Live testing confirmed that a bounded summary-generation failure leaves the canonical message intact, short completed assistant output can be summarized and persisted, later user/assistant summaries can be reused, and the aggregation path runs. The summary viewer is read-only and reports persistence status; it does not prove which summaries were selected for a particular inference. Context diagnostics provide that inference-side evidence.

Summary quality and inference presentation remain future refinements. Live examples showed repeated story details, `OPEN` content that sometimes describes absent information, and unreliable model interpretation of `#n` references. These observations do not invalidate the implemented mechanics and are not acceptance blockers for this slice.

## 9. Closeout

P8.6's implemented scope is complete. Strategy 0 is supplied by the P8.5 budget/trim foundation; Strategy 1 and Strategy 3 are delivered here. Strategy 2 remains retained but inactive. No additional runtime changes are required for this closeout.

After the permanent Context Management architecture and roadmap have been reconciled against this slice, retire this TEMP slice and its implementation-record companion. Preserve only verified implementation facts and acceptance evidence in permanent documentation.
