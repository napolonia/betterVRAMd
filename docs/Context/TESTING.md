# Context Manager Testing and Acceptance

## Last recorded acceptance

The Context baseline was user-run on 2026-12-24, branch `vmm-sleep-wake`:

- Focused Context/Worker/configuration set: **77 passed**.
- Full Python suite: **2,790 passed in 275.92s**.
- Live model testing confirmed that Strategies 1 + 3 + 0 work together, including per-message summary persistence and temporary deterministic aggregation.

The live run also confirmed the intended bounded-summary behavior: an individual source message that cannot fit the summary-generation budget receives no summary; its canonical message remains intact. A short completed assistant response was summarized and persisted. Later historical summaries were reused by the aggregation path.

## Tool summary lifecycle acceptance

User-run on 2026-12-28, after Slice 4.A:

- Full Python regression suite: **403 passed**.
- JavaScript regression suite: **176 passed**.
- Live testing confirmed the corrected Tool-result flow: original results are retained canonically; only oversized completed results from Tools with effective `summary_enabled: true` are summarised; generated result summaries are used transiently in the current inference candidate and are not persisted.
- Tool-call JSON summaries remain persisted separately against their durable Tool events and are independent of `summary_enabled`.

The Summary Catalog chronological-placement correction was implemented after that recorded suite. Its browser validation remains a separate follow-up and is not covered by the counts above.

The read-only summary viewer reports saved/missing/stale persistence status. It does not indicate whether a saved summary was selected for a particular inference. Use the Context trace diagnostics for that evidence.

## Reproduce the focused baseline

```bash
.venv/bin/python -m pytest -q \
  tests/test_context_session.py \
  tests/test_worker_message_summaries.py \
  tests/test_cli_config.py \
  tests/test_config_persistence.py
```

The recorded result for this exact set was **77 passed in 7.26s**.

For the full Python regression suite:

```bash
.venv/bin/python -m pytest
```

The recorded result above is the 2026-12-24 user-run baseline. Re-run tests after subsequent source changes; do not treat this historical result as validation of later commits.

## Live acceptance interpretation

A missing per-message summary is not itself a failure. Strategy 1 makes one bounded attempt for the current user message and retains the canonical source when the summary cannot be produced within its own budget. Strategy 3 aggregates whatever valid historical summaries exist and explicitly marks missing entries in `CONTEXT`. Strategy 0 is the fallback if the complete inference candidate remains over budget.

The known quality limitations are separate from functional acceptance: some generated summaries may repeat facts, `OPEN` may describe missing information, and the model may not reliably interpret `#n` references. These are deferred summary-template/inference-presentation refinements.

## Historical test record

[history/P8_6_TOOL_CONTINUATION_TEST_RESULTS.md](history/P8_6_TOOL_CONTINUATION_TEST_RESULTS.md) records earlier manual and Tool-continuation testing from 2026-12-23. It predates the final Strategy 1 + 3 + 0 acceptance and includes behavior from an earlier implementation. It is retained for historical context, not as the current design or current acceptance baseline.
