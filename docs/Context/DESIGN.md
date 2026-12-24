# Context Manager Design

**Status:** Current production design, reconciled against the implementation on 2026-12-24.

**Architecture:** [ARCHITECTURE.md](ARCHITECTURE.md)  
**Native ↔ Worker protocol:** [IPC.md](IPC.md)  
**Implementation map:** [IMPLEMENTATION.md](IMPLEMENTATION.md)  
**Validation record:** [TESTING.md](TESTING.md)

## 1. Purpose and source of truth

The Context Manager prepares an inference representation from the canonical active Chat, current request instructions, and active-turn protocol state. It does not own or rewrite conversation history.

Canonical conversation messages remain authoritative. Per-message summaries are optional derived records. A Strategy 3 aggregate and any Strategy 0 reductions exist only in the current inference candidate.

## 2. Strategy set

The accepted production combination is **Strategy 0 + Strategy 1 + Strategy 3**.

| Strategy | Name | Role | Persistence |
|---|---|---|---|
| 0 | `history-trim-oldest-retry` | Fallback when the measured inference candidate exceeds its usable budget. | Request candidate only |
| 1 | Per-message summaries | Generate and persist a summary for the incoming user message and, after completion, the final assistant response. Reuse valid historical summaries. | One record per canonical message |
| 2 | Map/reduce | Legacy summarization machinery retained in the codebase but disabled in the production Worker path. | Not active in production |
| 3 | Deterministic aggregation | Combine available historical per-message summaries into one temporary inference-context message immediately before inference. | Request candidate only |

Strategy 3 requires Strategy 1. It is application-side aggregation, not another model call.

## 3. Strategy 1: per-message summaries

### Before inference

- The Worker identifies exactly one incoming current user message from the selected-source manifest.
- It attempts to load a valid saved summary for that message.
- If none exists, it makes one bounded summary-generation attempt for that message only.
- It does not backfill older user or assistant messages.
- The full canonical current user message remains in the inference candidate. Its summary is for later historical reuse, not a replacement for the current request.

### After inference

- The Worker may summarize the final assistant text only after a completed response.
- Responses ending with `length` or `tool_calls` are not summarized as final assistant outcomes.
- The API persists the summary after persisting the canonical assistant message, associating it with that message's ID and source fingerprint.

### Summary budget and failure

The summary request uses the active chat's `max_tokens` as its output reserve and the configured Context safety margin. The complete rendered summary prompt must fit its own usable input budget. There is one attempt per source message: no chunk splitting, retry, or Strategy 2 map/reduce.

If a summary is missing, invalid, stale, fails generation, or does not fit its own bounded budget, the canonical message remains untouched. Normal inference may continue if its own candidate fits.

## 4. Strategy 3: deterministic aggregation

When both summary switches are enabled, Context looks up valid summaries for eligible historical user/assistant messages and constructs one temporary aggregate in chronological order.

The aggregate has this structure:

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

Rules:

- Every eligible historical message receives one numbered `CONTEXT` entry.
- If no usable summary exists, its `CONTEXT` entry says `No summary available.`
- `RETAIN` and `OPEN` contain only entries whose summaries actually provide those sections. No duplicate missing-summary markers are added.
- Numbering is short, chronological, and one-based. It is not a database ID.
- The latest current user message remains separate and complete.
- The aggregate is built in application code immediately before inference. It is not sent to the summarization model, saved in the database, or made canonical.
- The current template is functional but not final. In particular, model interpretation of `#n` references and the quality of individual summary sections are known refinement areas.

## 5. Strategy 0: budget and fallback

For each managed inference stage, usable input budget is calculated from native effective slot capacity, the request's output-token limit, and the configured safety margin:

```text
usable_input_budget =
    effective_context_capacity
    - output_token_limit
    - ceil(effective_context_capacity * safety_margin_percent / 100)
```

The native route applies the chat template, processes text and multimodal content, and measures the complete candidate. The Context Manager uses native model-position measurements, not an estimate from visible message text. Native independently enforces its hard context limit.

If the candidate is too large:

1. While Strategy 3 aggregate entries remain, remove exactly the oldest aggregate entry, rebuild the aggregate, and request a fresh native measurement. This is always oldest-first and is not filtered by `protect_recent`.
2. Once the aggregate is exhausted, ordinary Strategy 0 trimming removes one oldest eligible historical canonical message or its summary representation per revision.
3. Re-run the complete native route and measure after every candidate change.
4. Accept the first candidate that fits. If no eligible history remains and required content still does not fit, fail before inference submission.

Ordinary history trimming is message-granular. `protect_recent` protects the configured newest completed exchanges from this ordinary trim; it does not change Strategy 3's oldest aggregate-entry reduction. The current user message and active-turn Tool protocol are not ordinary trim targets.

Both kinds of reduction affect only the inference candidate. They do not delete or rewrite canonical messages or saved per-message summaries.

## 6. Configuration

The relevant settings live under `[context]` and map to the following application settings:

| Setting | Meaning |
|---|---|
| `management_mode` | Selects Context management mode; the shipped template uses `managed`. |
| `safety_margin_percent` | Input headroom reserved from effective context capacity. Shipped default: 5%. |
| `history_retention` | `maximum` or `protect_recent` for ordinary history trimming. |
| `protected_recent_turns` | Number of newest completed exchanges protected from ordinary history trimming. |
| `message_summaries_enabled` | Strategy 1 master switch. Gates per-message generation, lookup/use, and persistence integration. |
| `message_summary_aggregation_enabled` | Strategy 3 switch; requires Strategy 1 to be enabled. |

When `message_summaries_enabled` is off, the per-message strategy is fully disabled: no summary generation, historical lookup/use, Strategy 3 aggregate construction, or summary persistence integration is performed. Strategy 3 cannot be enabled independently. The shipped template defaults both summary switches to disabled, history retention to `maximum`, and protected recent turns to zero. The actual live settings are user configuration and may differ from the template.

## 7. Deliberate exclusions and deferred work

These are not active production behavior:

- Strategy 2 map/reduce.
- A model-generated global conversation summary.
- Historical summary backfill.
- Splitting or retrying an oversized individual per-message summary.
- Active Tool-result summarization or rewriting.
- Persisting the Strategy 3 aggregate.
- Relevance retrieval, embeddings, or semantic selection of historical messages.

Summary-template and inference-presentation improvements can be designed later without changing the source-of-truth and persistence boundaries above.
