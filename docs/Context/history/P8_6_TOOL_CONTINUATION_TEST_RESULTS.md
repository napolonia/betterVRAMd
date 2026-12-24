> **Historical record:** This test report is from 2026-12-23 and predates the final Strategy 1 + 3 + 0 implementation and 2026-12-24 acceptance. Some summary behavior and strategy details in this report are superseded. Keep it only as historical evidence; use [../TESTING.md](../TESTING.md), [../DESIGN.md](../DESIGN.md), and [../ARCHITECTURE.md](../ARCHITECTURE.md) for current behavior.

# P8.6 Manual Summary and Tool Continuation Test Results

Date: 2026-12-23  
Branch: `vmm-sleep-wake`  
Implementation baseline: `77a271e1` — Improve manual context summary reduction

This checkpoint records the manual summary and live Tool-continuation tests performed against the implementation baseline above. It distinguishes successful coverage from failures that did not reach the behavior under test.

## Manual context summary

Live tests used `voltron-1.4-mini.Q8_0`, a Worker configured with `context_size=4096`, and `max_tokens=512`.

| Case | Source | Result | Coverage |
|---|---:|---|---|
| Below context capacity | 515 tokens, 4 messages | PASS: 107-token summary, 79.2% reduction | All 4 messages, key identifiers, dates, values, preferences and open details retained |
| Above context capacity | 4,622 tokens, 20 messages | PASS: 449-token summary, 90.3% reduction | 20/20 messages covered; recursive reduction recovered from an intermediate output-limit failure |
| Oversized single text message | 9,274 tokens | PASS: 161-token summary, 98.3% reduction | Start, middle and end anchors and their associated locations, dates and values retained |

For the 20-message case, the Scheduler completed the summary requests, drained its queue, and returned the Worker to sleep. The successful result included a recovered intermediate reduction attempt; the intermediate failure remains visible in logs but did not fail the overall summary.

The oversized single-message case was text-only. An oversized single multimodal message is not internally split and remains a known limitation if that one message alone cannot fit the available input budget.

## Automated checks

- Context session, context policy, context summarization and llama.cpp IPC focused tests: **96 passed** after the final prompt/parser changes.
- Context session and summarization focused rerun: **49 passed**.
- API regression `test_manual_summary_generation_uses_scheduler_request_and_persists_full_canonical_history`: **1 passed, 233 deselected**.
- Full `tests/test_api_server.py`: **234 passed** on an earlier iteration, before the final map-first/prompt/parser refinements; it was not rerun on the exact final commit.
- Native llama.cpp `test-server-ipc`: **1/1 passed**.
- Python compilation and `git diff --check`: passed.

The API regression verifies that manual summary generation uses a Scheduler request, persists the full canonical history as source material, preserves Tool protocol records, and does not mutate canonical Chat history.

## Live Tool continuation

A simple live WebUI Tool continuation passed using the Test Tool `echo` action.

Prompt marker: `P8.6-WORKER-CONTINUATION-20261223`  
Label: `p8.6-live-continuation`

Exact returned fields:

- `message`: `P8.6-WORKER-CONTINUATION-20261223`
- `label`: `p8.6-live-continuation`
- `fixture`: `mock-test-tool`
- `note`: `This result was generated locally by the harmless test fixture.`

Trace observations:
- The tool-bearing logical turn retained the same `turn_id` across its two inference stages.
- `stage_count=2`.
- Final context positions: 409; context size: 4096.
- No summary attempts or rejections.
- Worker Sleep was acknowledged and the Worker returned to sleeping.

Qualification: the available trace excerpt showed the Manager-to-Worker and Worker continuation sequence, but did not independently expose a distinct Scheduler queue event for this particular request. Do not treat this test alone as proof of the Scheduler queue path.

## Tool-result context-pressure attempts

Earlier H4 attempts occurred before implementation commit `77a271e1` and are historical failures, not validation of the committed summary implementation:

- Request `3560292625678338`: four Echo calls with 500-character payloads; Tool calls were generated, then the turn failed because current and protected context exceeded the usable input budget.
- Request `3560292625678339`: eight requested report calls; the model returned short placeholders rather than the requested long reports, then hit the same context-budget failure.
- Request `3560292625678340`: repeated continuation produced approximately 21 Tool calls, then malformed Tool-call JSON; the turn failed before completion.

A post-commit WebUI attempt used request `24890136592395`, turn `turn-fxsKYqawvGLYKeE3lZDAx1RW`. It failed with:

```
Worker chat stream contained invalid JSON Tool-call arguments: [{]
```

There were **no valid Tool-call events** for this request. The failure occurred before Toolbox execution, so it did not test Tool-result context accumulation, summary triggering, or summary recovery. The long exact-copy payloads and generation budget may have contributed to poor Tool-call generation, but this run does not establish the root cause.

## Follow-up investigation: malformed Tool-call arguments

This is a proposed direction, not an implemented change.

The malformed-arguments failure should be handled as a general inference protocol problem rather than by hard-coding test payload lengths or prompt behavior.

Proposed responsibility split:

1. **llama.cpp inference adapter:** detect and classify malformed Tool-call argument JSON at the model/backend response boundary. Preserve the tool name, raw arguments and parse diagnostics in a typed error/result. Do not silently fabricate or guess arguments.
2. **Worker:** own any bounded recovery because it owns the inference turn and continuation state. A correction attempt, if supported, should remain within the same logical turn and continue through the Scheduler.
3. **Toolbox:** receive only validated arguments; it should not attempt to repair model output.

Before implementation, inspect the current llama.cpp response parsing path and Worker error/continuation handling. Determine whether malformed arguments arrive as a complete invalid JSON value, a truncated stream, or a parser/transport framing issue. Keep these cases distinguishable. Add focused tests for the observed `[{]` failure and for truncation/stream completion boundaries. No automatic repair policy has been implemented or validated yet.

## Change and push status

No application code, configuration, model files, or other local system state was changed during the latest browser test. The failed request was runtime-only. This document records test evidence and the proposed investigation; it does not claim a code fix.
