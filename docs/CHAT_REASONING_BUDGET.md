# Chat reasoning budget and incomplete-turn recovery

**Status:** Approved implementation reference  
**Priority:** 0  
**Decision date:** 2026-12-07  
**Related roadmap:** [ROADMAP.md](ROADMAP.md#priority-0--chat-completion-safety-and-conversation-recovery)

This document records the intended design, fork-specific capabilities, and implementation/acceptance evidence. **P0 was closed on 2026-12-11.** The user confirms real inference testing has already been performed; exact behaviour is model/template-dependent. The user-run full regression baseline is **1,030 Python tests in 132.56s** and **96/96 Node tests**. The local llama.cpp checkout and its capability-reporting work are recorded below as implementation provenance. Mock Runtime coverage validates manager/API capability handling and safe fallback, not the actual llama.cpp token sampler or every model template. No additional live model or GPU test is required for P0 closure.

## Historical implementation checkpoint — 2026-12-08

The first source implementation slice has been added to betterVRAMd. The latest user-run collective validation on 2026-12-08 passes **870 Python tests** and **22 Node tests** across request-history, streaming and Markdown rendering. This confirms the current non-GPU regression baseline; it does not replace local llama.cpp model-template, live inference, or full-browser acceptance. The local fork is synchronized to `ec3cab9ef7902a0f9dea320bcfec418ba2d317a7`; `llama-server` and `test-chat-template` were rebuilt, and the template capability test passed. No live model or GPU validation has been performed. The current code now:

- Adds runtime-editable and persistent inference settings `reasoning_budget_tokens` (default 256), `reasoning_answer_reserve_tokens` (default 128), and `reasoning_transition_reserve_tokens` (default 8).
- Calculates the per-request reasoning cap as `min(configured_reasoning_cap, max_tokens - answer_reserve - transition_reserve)`, clamped at zero. The transition margin accounts for forced end-marker tokens. This never increases the request's total `max_tokens`.
- Stores the calculated cap on the scheduler request, so request metadata/history and retry snapshots retain it.
- Passes the cap through native and multimodal Chat requests to the custom llama.cpp server.
- Relies on the fork's Chat-template parser to supply the actual model-specific reasoning start/end token sequences. The fork now reports `supports_reasoning_budget` in `chat_template_caps`, true only when the active template produces both a start tag and at least one end tag. betterVRAMd sends the budget only when this capability is true; older server builds fail closed.
- Treats any completed chat result with no non-empty final answer as an incomplete conversation turn, whether or not reasoning was emitted. Available reasoning/partial output is preserved in the conversation record, and both streaming and non-streaming API results carry the incomplete marker.
- Keeps incomplete turns visible in the transcript but excludes the unanswered user message and incomplete assistant turn from subsequent model context, allowing a follow-up to start cleanly. The SQLite-backed `/turns` API now also skips the persisted incomplete pair when reconstructing history, while retaining earlier completed exchanges.
- Displays the effective reasoning cap for the current `Max tokens` value, the answer reserve, and the transition reserve in Chat. It reports whether the active server/template confirms usable reasoning end markers; older servers fail closed.

Prompt-fit failures that remain after older-turn trimming now surface as the distinct `context_overflow` API error in streaming and non-streaming Chat. They remain failed/retryable submissions, separate from a generation that reaches its limit without producing a final answer. These API and conversation regressions are included in the user's latest 870-test Python pass.\n\nP0 acceptance closeout — 2026-12-11:

1. The user confirms real inference testing has already been performed. Its exact outcome depends on the selected model and chat template; P0 does not impose a universal output expectation across models.
2. Deterministic manager tests cover a reasoning channel with budget support, a reasoning channel without budget support, and no reasoning channel. The manager forwards the budget only for the supported profile and safely follows a final-only path when reasoning is unavailable.
3. A reasoning-only completion ending at the generation limit is exercised through the real manager and conversation API. Persistence marks it incomplete, retains reasoning, and does not create a misleading empty final answer.
4. Existing API and Node regression coverage exercises incomplete/empty/partial terminal outcomes, cancellation/interruption, context overflow, retry, browser restoration, atomic context trimming, attachment retention/exclusion, and persistent follow-up reconstruction.
5. The user's full regression run on 2026-12-11 passed **1,030 Python tests in 132.56s** and **96/96 Node tests**.
6. The Mock Runtime is an orchestration/capability test double. It does not emulate llama.cpp's token sampler or certify every model template. No further live model/GPU testing is required for P0 closure.

P0 is complete. Reopen only for a reproducible regression or a newly identified model/template defect.

The initial defaults are policy starting points, not hardware- or model-validated optimums. They can be adjusted in Settings → Configuration → Inference.

---

## 1. User-visible failure to prevent

A conversation can become unusable when a model emits Thinking/reasoning but reaches its available context or generation limit before producing a final answer. The inference is currently surfaced as a failed request, and the affected conversation can then refuse later prompts. Starting a new conversation may still allow inference.

Treat this as two related but distinct defects:

1. **Generation completion safety:** reasoning must not consume all generation capacity needed for a final answer.
2. **Conversation recovery:** a reasoning-only or otherwise partial assistant turn must remain incomplete and recoverable. It must not permanently close the conversation or poison subsequent context.

Do not assume every occurrence is a queue or worker failure. Preserve genuine runtime/worker errors as distinct failure classes.

## 2. Existing llama.cpp fork capability

Inspection of the custom `napolonia/llama.cpp` branch `bettervramd-vmm` found an existing reasoning-budget sampler:

- `common/reasoning-budget.h`
- `common/reasoning-budget.cpp`
- `common/sampling.h`
- `common/sampling.cpp`
- `common/common.h`
- `tools/server/server-schema.cpp`
- `tools/server/server-context.cpp`

The relevant sampling parameters in `common/common.h` are:

- `reasoning_budget_tokens`: `-1` disables the token budget; non-negative values set the reasoning token allowance.
- `reasoning_budget_start`: token sequence that starts a reasoning block.
- `reasoning_budget_end`: one or more accepted reasoning end sequences.
- `reasoning_budget_forced`: token sequence forced when the budget is exhausted, normally a configured transition/message followed by an end marker.
- `reasoning_budget_message`: message injected before the end marker when the budget is exhausted.
- `reasoning_control`: arms the sampler for an explicit mid-generation reasoning-end control action.

In `common/sampling.cpp`, the sampler is installed when start and end sequences are configured and a reasoning budget, lazy grammar, or runtime reasoning control is enabled. It is initialized with already-prefilled tokens so it can recognize whether generation begins inside a reasoning block.

The sampler in `common/reasoning-budget.cpp` tracks reasoning start/end token sequences, counts tokens while inside the reasoning block, and, when the configured budget is exhausted, forces the configured transition sequence. It waits for a complete UTF-8 sequence before forcing if the limit is reached mid-character. It also supports natural end markers and can re-arm for a subsequent reasoning block.

The server schema contains request-level configuration names:

- `reasoning_control`
- `reasoning_budget_tokens`
- `reasoning_budget_start_tag`
- `reasoning_budget_end_tags` (with singular `reasoning_budget_end_tag` alias)
- `reasoning_budget_message`

The server context also handles a runtime reasoning-end control action. It rejects the action unless reasoning control was enabled for that completion, otherwise it forces the sampler to end the reasoning phase.

**Important:** this is a low-level mechanism, not a complete accepted betterVRAMd feature. Source inspection confirms the server parses `reasoning_budget_tokens`, derives template tags, and forwards them to sampling. The fork now also exposes `supports_reasoning_budget` in template capabilities, and betterVRAMd uses that signal to fail closed. The local checkout and rebuilt server were verified on 2026-12-08 at commit `ec3cab9ef7902a0f9dea320bcfec418ba2d317a7`; the template capability unit test passes. Verify the actual model's `/props` response before relying on the budget.

## 3. Required betterVRAMd responsibilities

betterVRAMd must own policy and budget calculation. llama.cpp should enforce the token transition once given a validated configuration.

### 3.1 Discover the active model's reasoning format

- Inspect the active model's actual chat template and metadata. Do not hard-code `<think>` / `</think>` as universal markers.
- Resolve start and end markers from the model/template's supported metadata or an explicit, validated per-model override.
- Support multiple valid end markers when the template uses them.
- If markers cannot be identified confidently, do not enable forced transitions. Use the safe fallback in section 3.4.
- Keep this configuration associated with the model/template, not with a global assumption based on model family alone.

### 3.2 Reserve final-answer capacity

Maintain separate limits for:

- available context capacity after prompt construction;
- the overall generation allowance (`max_tokens`);
- the reasoning token budget;
- the minimum final-answer reserve.

The reasoning budget must be bounded by both the configured reasoning limit and the remaining generation allowance after reserving the answer and the forced transition sequence:

`reasoning_budget <= max_tokens - minimum_answer_tokens - transition_reserve_tokens`

Also ensure the overall generation allowance itself fits the remaining context window after prompt tokens and required safety margin. A reasoning cap cannot repair a prompt that already fills the context window.

Do not increase `max_tokens` to compensate for the reasoning budget. The reasoning budget is a subdivision of the existing total allowance, not extra generation capacity. The current transition reserve defaults to 8 tokens; keep it configurable because template end-marker tokenization can vary.

Make the answer reserve configurable with a conservative default and validate that the combined values are sensible. If the total allowance is too small to provide both phases, report that clearly rather than silently setting an impossible budget.

### 3.3 Force a supported transition, not a blind truncation

- Pass the model-specific start/end sequences and reasoning token budget to the custom server only after validating them against the active model/template.
- Configure a transition message only if the template/fork contract expects it.
- Allow the model to continue generation after the forced reasoning end so it can produce a final answer within the remaining overall token allowance.
- Preserve natural completion when the model ends Thinking before the cap.
- Record whether the transition was natural, budget-forced, or unavailable.
- Do not use a generic textual instruction or append guessed special tokens as a substitute for the sampler's token-sequence mechanism.

### 3.4 Safe fallback for unsupported templates

For a model with no separable reasoning channel, unknown markers, or no verified transition path:

- Do not send guessed start/end token sequences.
- Keep the total generation limit authoritative.
- Apply a documented conservative fallback, such as disabling separate reasoning budgeting for that model while retaining the overall answer allowance and incomplete-turn recovery.
- Surface that separate Thinking budgeting is unavailable for the selected model rather than implying it is active.

A two-phase generation strategy may be considered later, but it must not be introduced implicitly as part of the first sampler integration.

## 4. Incomplete-turn and conversation recovery

A chat response with no non-empty user-facing final answer must be represented as an **incomplete assistant turn**, whether it ends after reasoning or produces no visible text at all. It is not a successful completed answer and must not become an unrecoverable conversation failure.

Required behavior:

1. Preserve the partial reasoning/output and the termination classification in request history and persistent conversation storage.
2. Keep the conversation open and the composer usable for a subsequent prompt or retry.
3. Ensure in-memory chat state and reloaded persistent state produce the same result.
4. Define whether partial reasoning is included in the next model context. Default to excluding internal reasoning-only content from subsequent prompt context unless there is an explicit, safe reason to include it. Preserve it in diagnostics/history according to the existing Thinking visibility policy.
5. Do not convert an incomplete assistant turn into an ordinary empty assistant message that can be mistaken for a completed response.
6. Keep cancellation, context exhaustion, generation-budget exhaustion, and genuine worker/runtime failure distinguishable.
7. Make retry/follow-up behavior explicit. A user must be able to continue the same conversation without deleting it or starting a new one.

Review both browser state and API persistence. The browser currently retains a failed user turn in its in-memory chat history after a submitted request fails; verify that this does not create duplicated or malformed context when the user retries. Conversation restore must preserve the same incomplete-turn semantics.

## 5. UI and diagnostics

- Expose the configured Thinking budget and reserved answer capacity in the relevant Chat generation controls or model-specific settings.
- Make unavailable/unsupported model behavior visible.
- Keep request metadata sufficient to diagnose total `max_tokens`, reasoning budget, answer reserve, detected template markers (or why unavailable), actual completion reason, and whether a forced transition occurred.
- Do not expose hidden/internal reasoning in places where the existing Thinking visibility policy would not show it.
- Error copy should say that the turn was incomplete and can be continued when that is the actual condition. Do not tell users to inspect worker status for a known budget exhaustion.

## 6. Implementation sequence

1. **Trace current failure classification.** Follow a reasoning-only completion through llama.cpp stream events, worker/client result handling, manager, API persistence, conversation history, and browser composer state. Identify the exact event/error that currently marks it failed.
2. **Verify fork request plumbing.** Inspect server schema parsing and chat-completion request-to-sampler propagation on the exact fork commit used by betterVRAMd. Verify request-level configuration and runtime-control behavior without assuming the schema declaration is sufficient.
3. **Inspect model templates.** Read actual template metadata for the supported test models and establish marker resolution. Do not infer markers solely from model names.
4. **Implement budget calculation and propagation.** Add validated per-model reasoning configuration, calculate the bounded reasoning allowance and answer reserve, and pass supported fields to llama.cpp.
5. **Implement incomplete-turn semantics.** Persist partial output and a recoverable status; preserve conversation usability and define context inclusion rules.
6. **Update UI and diagnostics.** Show effective limits and distinguish recoverable incomplete output from real inference failure.
7. **Add regression tests before hardware acceptance.** Coverage now includes budget arithmetic, manager assignment, native/multimodal payload forwarding, reasoning-only API results, and a persistent `/turns` follow-up after an incomplete exchange. The user-run collective non-GPU suite now passes 870 Python tests and 22 Node request-history/streaming/Markdown tests. Remaining acceptance includes sampler integration/request serialization where testable, natural and forced transitions, unsupported templates, context exhaustion against the actual local server/model, full browser persistence/restore, retry, cancellation, and genuine worker failure.
8. **Run model/GPU acceptance only in a separately authorized idle-GPU session.** Verify the actual model template and server binary, natural Thinking completion, forced transition to final answer, answer reserve, repeated turns in the same conversation, and SLEEP/WAKE compatibility.

## 7. Acceptance criteria

- A supported reasoning model cannot consume the entire generation allowance with Thinking while leaving no configured final-answer capacity.
- When the reasoning budget is exhausted, llama.cpp transitions out of the reasoning block using the verified template-specific token sequence and can continue into a final answer.
- Total `max_tokens` and remaining context limits remain authoritative.
- Unsupported templates do not receive guessed token markers and degrade safely.
- Reasoning-only, empty-answer, and context-exhausted output is retained as incomplete and the same conversation accepts a subsequent prompt.
- Reloading the conversation preserves its incomplete/recoverable state.
- Genuine runtime/worker failures remain distinguishable and do not get mislabeled as budget exhaustion.
- Regression tests cover the above. Live model behaviour is model/template-dependent; the user confirms real inference testing has already been performed, and no additional GPU acceptance is required for P0 closure.

## 8. Research snapshot

The custom llama.cpp fork was inspected on 2026-12-07 and updated on 2026-12-08, branch `bettervramd-vmm` at branch head `ec3cab9ef7902a0f9dea320bcfec418ba2d317a7`. Relevant source files and observed blob SHAs:

| File | Blob SHA |
|---|---|
| `common/common.h` | `cacc1b5652b0806a9b552553ae735339fe30ec90` |
| `common/sampling.cpp` | `078bfd984f424573199841633a7fb419ea5d5591` |
| `common/reasoning-budget.cpp` | `ac2cd261db08b0726a8c57385986483b0f2cd83e` |
| `common/chat.cpp` | `473dedbef2746455769dfa7074a77d0ce124ce2b` |
| `tools/server/server-schema.cpp` | `e111e983de6f86e8d1053b0d8b7d132828b559f4` |
| `tools/server/server-context.cpp` | `abb1c3229d4649facf8a4e6f67def58f8aa9fcc6` |

The capability regression assertions were added to `tests/test-chat-template.cpp` (blob SHA `8d16e2ce028bf170f3dd3851a2f2476e9517e722`). The llama.cpp branch head at the time of this documentation update was `ec3cab9ef7902a0f9dea320bcfec418ba2d317a7`.

The local checkout matches the recorded branch head as of 2026-12-08. The `llama-server` and `test-chat-template` targets were rebuilt from it; the capability test passed. The actual model-specific runtime capability and forced transition still require model acceptance.

The research snapshot records source provenance. Subsequent betterVRAMd non-GPU validation passed (latest user-run checkpoint: 870 Python tests and 22 selected Node tests); no live model load or GPU validation is implied.
