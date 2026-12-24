# P8.5 — Context Budgeting and Request-Only Compaction (TEMP)

**Status:** P8.5 Strategy 0 implementation complete and user-verified. This slice records native per-stage budget validation and request-only oldest-first history trimming. P8.6 adds per-message summaries and temporary aggregation; the combined P8 acceptance is recorded in the P8.6 slice and Context Management architecture.

**Branch:** `vmm-sleep-wake`

**Architecture:** [Context Management Architecture (TEMP)](CONTEXT_MANAGEMENT_ARCHITECTURE.md)  
**Prior investigation/plan:** [Context Budgeting and History Compaction (TEMP)](CONTEXT_BUDGETING_TEMP.md)  
**Native stage-gate foundation:** [P8.4.3 Native Stage Gate (TEMP)](CONTEXT_P8_4_3_NATIVE_STAGE_GATE_SLICE_TEMP.md)

## 1. Objective

Replace the explicit P8.4.3 pass-through compatibility handler with an opt-in managed Context policy that budgets every persistent native model-turn inference stage and safely compacts only the request representation when required.

The same policy must cover:
- Initial inference.
- Every Tool-result continuation stage, including multiple rounds within one pending assistant turn.
- Retry, Edit, Regenerate and Branch requests after their normal canonical context reconstruction.
- Text and currently supported multimodal chat inputs.

P8.5 implements deterministic request-only oldest-first compaction. It does **not** implement durable summaries, summary generation, hierarchical summarization, semantic retrieval, or Tool-result rewriting. Those remain separate optional follow-up capabilities. A Chat must work correctly without any saved summary.

## 2. Non-negotiable invariants

1. Canonical active Chat history remains the source of truth. No compaction operation edits or deletes database messages.
2. The pinned `context_source` remains unchanged for the full native logical turn.
3. Each trim revision removes exactly one oldest eligible historical canonical message (or its summary representation) from the inference candidate. The selected message's persisted Tool-protocol components are removed with their owning assistant message.
4. Request instructions, the current user request, and active-turn additions remain unchanged.
5. Persisted assistant Tool protocol entries are removed only together with their owning historical assistant message.
6. Active assistant Tool-call/result messages remain intact, ordered, and paired. Never truncate arbitrary Tool output or structured payloads.
7. Every revised candidate is reprocessed by the full native route and revalidated using fresh native measurements.
8. No candidate is submitted unless it satisfies both the app usable-input budget and native hard prompt limit.
9. If mandatory/current/active-turn content cannot fit after all eligible history is removed, fail before inference submission with an actionable error.
10. Context Management does not own model selection, sleep/wake, scheduling, Tool execution, or canonical conversation persistence.
11. The P8.4.3 `pass_through` compatibility mode remains available and unchanged. Missing handlers remain fail-closed.

## 3. P8.4.3 integration contract

The native stage gate already supplies the required cycle:

- `context_prepare` includes the candidate messages, aligned provenance, pinned source manifest, request instructions/configuration and dependencies.
- The Worker-owned `ContextEventExecutor` invokes the selected handler off the IPC reader.
- `context_validate` supplies measurements after template/media/token processing and task construction, immediately before native task submission. It does not repeat the candidate messages; the Context service must retain the candidate established by `context_prepare`.
- `accept` submits the already-processed task.
- `revise` replaces structured messages/provenance, advances the candidate revision, and re-enters the complete native route.
- `fail` terminates the logical turn without task submission.
- Tool continuation begins a new stage with a new stage sequence, revision zero, the same pinned source snapshot, and accumulated active-turn additions.

A managed Context session therefore needs per-logical-turn candidate state. It must be updated when a revision is returned and released when `WorkerProcess.run_model_turn()` completes or raises. It must support concurrent logical turns on one Worker by keying state by `turn_id`; it must not be a process-global single candidate.

## 4. Source-audit findings (Group A)

The following were verified against current application/native source:

### Request construction and provenance
- API execution-time refresh reconstructs the selected context from the authoritative ConversationDatabase snapshot.
- The selected canonical history consists of eligible historical messages plus the current user message. The ordinary trim policy removes one eligible historical message per revision; it does not require removing an entire user/assistant exchange at once. Persisted assistant Tool protocol is expanded into structured inference messages and carries provenance back to its owning assistant database message.
- Request system/developer instructions have separate `request_instruction` provenance.
- Native Tool-call/result messages accumulated during the current logical turn have `active_turn_addition` provenance and absolute candidate-array message indices.
- The source manifest contains ordered canonical message IDs, positions, roles, fingerprints, selection kinds, assistant outcomes and external content dependencies. The current user is explicitly marked `current_user`.
- The source snapshot is pinned for the native logical turn. Compaction must change only the candidate arrays, not the source manifest.

### Native accounting
- `slot_context_capacity` is the effective per-slot context capacity after native per-slot/training-context caps.
- `server_token_count` is the processed server token-list size. It can include multimodal placeholders and is not interchangeable with model positions.
- `model_position_count` is `task.tokens.pos_next()`, the total model positions after multimodal processing. Use this as the policy's prompt-cost metric; retain server token-list count as a diagnostic.
- `output_token_limit` is the parsed request `n_predict` value reported at the post-processing validation boundary. The persistent API model-turn path supplies a positive `max_tokens` value.
- Manager's `reasoning_budget_tokens` is calculated as a subdivision of `max_tokens`: `min(configured_reasoning_cap, max(0, max_tokens - answer_reserve - transition_reserve))`. It does not add another generation reserve. Do not double-count it.
- Native hard prompt-limit enforcement remains authoritative. The app policy adds generation headroom and an optional safety margin before allowing a task to be posted.

### Existing handler/session gap
- The current pass-through handler is stateless and accepts every validation. It is intentionally not a policy implementation. The managed session handler retains candidates but currently returns a typed `context_policy_unavailable` failure at validation until Group D installs the real policy.
- Validation events carry measurements/correlation, not a second copy of the candidate. A managed handler must retain the most recent prepared/revised candidate per `turn_id`.
- `WorkerProcess.run_model_turn()` is the natural logical-turn lifetime boundary: it synchronously dispatches the complete native turn, including Tool pauses/resumes, and can release that turn's Context session in a `finally` path. Confirm concurrency and exception behavior with focused tests before implementation.

## 5. Proposed first policy

### Budget calculation

Use the native measurements for each processed candidate:

`safety_margin_tokens = ceil(slot_context_capacity * safety_margin_percent / 100)`

`usable_input_budget = slot_context_capacity - output_token_limit - safety_margin_tokens`

Accept when `model_position_count <= usable_input_budget`. The native hard prompt limit remains an independent final guard.

For persistent managed model turns, `output_token_limit` should be the positive request `max_tokens`. The reasoning budget is already contained within that total generation allowance and is not added again.

If capacity, output limit, or model-position measurement is missing/invalid, fail closed with a typed Context error. Do not substitute global config context size, visible-text estimates, or `server_token_count` for model positions.

### Oldest-first request-only compaction

When a candidate exceeds the usable budget:

1. Identify the oldest eligible canonical historical message still represented in the current candidate.
2. Remove that one message and any persisted Tool-protocol components owned by that assistant message.
3. Preserve request instructions, current user message, active-turn additions, and every other candidate message.
4. Return `revise` with aligned messages and provenance.
5. Let native rerun the full route and report fresh measurements.
6. Repeat one message at a time until the candidate fits or no eligible historical message remains.
7. If mandatory/current/active-turn content still exceeds the usable budget, return a typed preflight failure.

The source manifest and dependencies remain pinned and unchanged. The candidate provenance must remain a valid ordered subsequence accepted by the native validator. No arbitrary Tool-result reduction is part of P8.5.

### Implemented configuration defaults

- Context mode: `managed` is the shipped template default; explicit `pass_through` remains available for compatibility, and the Pydantic fallback remains `fail_closed`.
- Safety margin: **5%** of effective per-slot context capacity, rounded up to whole model positions.
- History retention policy: **maximum context** by default, retaining as many recent complete eligible turns as fit.
- Optional alternative: **protect recent turns**, with a configurable count of latest completed eligible exchanges that cannot be removed; if those plus mandatory material cannot fit, fail clearly.
- No summary generation or summary persistence in P8.5. If request-only compaction is insufficient for continuity, optional summaries are a later slice, not a prerequisite.

**User-approved defaults (2026-12-22):** The user approved the managed-mode default after P8.5 verification, the 5% effective per-slot safety margin, maximum-context retention, and the optional protected-recent-turns alternative. The safety margin and retention values remain configurable, not hardcoded.

### Final Group B configuration contract

The following settings are persisted in the `[context]` section and exposed in Advanced Settings. They are restart-required because the Worker owns the handler and captures its config at construction; a running logical turn also pins its policy inputs for all stages.

| Field | Default | Validation | Meaning |
|---|---:|---|---|
| `context_management_mode` | `managed` in shipped template; model fallback `fail_closed` | `fail_closed`, `pass_through`, `managed` | Managed is the default; `pass_through` remains an explicit compatibility option. |
| `context_safety_margin_percent` | `5.0` | finite number, 0-100 inclusive | Percentage of effective per-slot context capacity, rounded up to whole model positions. |
| `context_history_retention` | `maximum` | `maximum` or `protect_recent` | Maximum removes oldest eligible history as needed. Protect-recent makes messages belonging to the configured latest completed canonical exchanges ineligible for removal. |
| `context_protected_recent_turns` | `0` | integer, 0-1000 | Number of latest completed canonical exchanges protected when retention mode is `protect_recent`. Ignored by `maximum`. |

Settings are persisted through the existing user config override mechanism. They require a Worker/application restart to take effect; they do not mutate a running stage's pinned policy. The shipped template selects `managed`; the fallback remains `fail_closed` and explicit `pass_through` remains available.

### Typed policy failures

- `context_policy_unavailable`: managed mode is selected before its policy is ready. This transitional guard already exists in Group C.
- `context_measurement_invalid`: required native measurement is absent, malformed, non-finite, negative where prohibited, or internally inconsistent. Fail closed; do not estimate from visible text.
- `context_budget_exceeded`: after all eligible history has been removed, mandatory/current/active-turn content still exceeds the usable input budget. Fail before native task submission.

For `context_budget_exceeded`, include numeric diagnostics when available: `model_position_count`, `usable_input_budget`, `slot_context_capacity`, `output_token_limit`, `safety_margin_tokens`, and `protected_recent_turns`. Do not include prompt text, message content, attachment bytes, or Tool payloads in the error.

## 6. Ordered implementation groups

### Group A — Source and contract reconciliation
- [x] Reconcile P8.4.3 event fields, candidate provenance, native measurement semantics and turn lifetime.
- [x] Verify current API max_tokens and reasoning-budget semantics.
- [x] Trace canonical complete-turn selection and persisted Tool-protocol provenance.
- [x] Identify the required per-turn Context candidate/session state and cleanup boundary.

### Group B — Policy decisions and setting contract
- [x] User review/approval of managed-mode, 5% safety-margin and history-retention defaults (2026-12-22).
- [x] Finalize config field names, bounds, persistence and restart/live-application behavior.
- [x] Finalize typed preflight errors and diagnostics exposed for a rejected mandatory candidate.
- [x] Confirm no summary persistence/generation or Tool-result compaction enters this slice.

### Group C — Worker-owned Context session
- [x] Add a managed Context handler/service selected only by explicit `context_management_mode = "managed"`.
- [x] Retain candidate messages, provenance, source identity, instructions, dependencies and request configuration per `turn_id`.
- [x] Add an atomic candidate replacement operation that advances the exact stage revision once; Group D will connect the policy's `revise` decision to it.
- [x] Preserve independent sessions for concurrent logical turns on one Worker, keyed by `turn_id`.
- [x] Release session state in the `run_model_turn()` `finally` path for normal return, native error, cancellation and exceptions; Worker shutdown also clears all sessions.
- [x] Keep pass-through and fail-closed behavior unchanged; managed mode is a separate explicit selection.

### Group D — Budget and compaction policy
- [x] Validate native measurement types/ranges and compute usable input budget from per-slot capacity, request output limit and safety margin.
- [x] Use `model_position_count` for text and multimodal candidate cost; retain server token-list count as a validated diagnostic only.
- [x] Implement oldest-first removal of complete eligible canonical user/assistant turns, grouping persisted Tool protocol with its owning assistant row.
- [x] Preserve request instructions, current user message, active-turn additions, newer turns and pinned source manifest.
- [x] Return one revised candidate per native validation cycle; native re-runs the complete route and supplies fresh measurements.
- [x] Fail before task submission when mandatory/current/active content cannot fit, with typed numeric diagnostics.
- [x] Track bounded progress through compacted-turn count and removed canonical message IDs; no fixed Tool-round limit is introduced.

### Group E — Configuration and user-visible diagnostics
- [x] Add managed mode and approved policy settings to validated config and Advanced Settings inventory.
- [x] Keep `config/default.toml` explicit and backward-compatible; the shipped mode remains `pass_through` until all P8.5 verification is complete.
- [x] Expose useful context budget/compaction outcome in request diagnostics without leaking internal Context events into the public turn stream.
- [x] Ensure settings changes do not mutate a running stage's already-pinned policy inputs.

### Group F — Focused regression coverage
- [x] Initial request fits unchanged and causes no revision.
- [x] Oldest eligible historical message is removed first; other messages remain unless selected by a later revision.
- [x] Persisted Tool protocol is removed only with its owning assistant message.
- [x] Current user, instructions and active-turn Tool exchange remain byte/structure-identical.
- [x] Exact budget boundary accepts; one position over triggers revision.
- [x] Output reservation and safety-margin arithmetic, including rounding and invalid values.
- [x] Reasoning budget is not double-counted against max_tokens.
- [x] Multiple Tool pause/result/resume stages re-budget correctly using the same pinned source.
- [x] Multimodal accounting uses model positions, not server token-list count.
- [x] Mandatory content that cannot fit fails before task submission.
- [x] Canonical database history, attachments and persisted Tool protocol remain unchanged after compaction.
- [x] Retry/Edit/Regenerate/Branch reconstructed requests receive the same preflight.
- [x] Concurrent logical turns on one Worker do not share candidate state.
- [x] Cancellation, Worker shutdown and terminal errors release session state.
- [x] Pass-through and fail-closed modes retain their current semantics.

### Group G — User-run verification
- [x] Run focused Python Context executor/Worker/config/database tests.
- [x] Run native `test-server-ipc` regression target.
- [x] Run targeted API/conversation tests for initial and resumed native turns.
- [x] User verifies a long ordinary chat under a deliberately small context and observes successful oldest-first compaction.
- [x] User verifies a real Tool-assisted turn completes, then a later ordinary-text turn compacts the completed Tool exchange as eligible history and completes successfully.
- [x] Confirm a request that should be compacted succeeds without backend overflow; confirm oversized protected active-turn content fails with the typed preflight error rather than being truncated.

### Group H — Final review and closeout
- [x] Review Worker policy/session, native IPC contract, candidate provenance, and all P8.5 invariants.
- [x] Confirm policy/session code does not mutate canonical database history and Scheduler/Manager/Worker lifecycle ownership remains unchanged.
- [x] Record commits, exact user-run commands/results, and test-harness limitations.
- [x] Update `docs/worker-ipc.md`, `docs/DEVELOPMENT_STATUS.md` and `docs/ROADMAP.md` after behavior verification.
- [x] Verify the foundational managed budgeting and request-only history-compaction path with focused tests and user-run runtime checks.
- [ ] Do not treat this checkpoint as completion of the broader Context Management design; define and implement the next behavior slices before claiming overall feature completion.

## 7. Explicit exclusions

- Durable summary schema, summary generation/refresh, summary invalidation and hierarchical summaries.
- User Memory or Toolbox Memory tools.
- Semantic retrieval, embeddings, vector stores or automatic Library injection.
- Tool-result truncation, rewriting, summarization or retrieval.
- Changes to canonical ConversationDatabase history selection or persistence.
- Changes to Scheduler/Manager/Worker sleep-wake ownership or native Tool execution.
- Changes to native hard context enforcement or automatic context resizing.
- Broad refactors of the native route or IPC protocol.

### Group G Manager/native and conversation regression checkpoint (2026-12-22)

The user ran:

```bash
.venv/bin/python -m pytest -q \
    tests/test_manager_parallel_inference.py \
    tests/test_llama_cpp_chat.py
```

Result: **79 passed in 0.86s**.

The preceding 259-test run included the full `tests/test_conversation_api.py` suite, including queued context refresh, active/persisted Tool provenance, and canonical-history/attachment immutability tests. Together these runs cover the API/conversation path, native Manager dispatch and resumed Tool-turn lease behavior. Group G automated regression items 1-3 are complete.

### Group G targeted native-turn regression checkpoint (2026-12-22)

The user ran:

```bash
.venv/bin/python -m pytest -q \
    tests/test_manager_parallel_inference.py \
    tests/test_llama_cpp_chat.py
```

Result: **79 passed in 0.86s**.

All automated Group G checks are now green: 259 focused Context/conversation Python tests, 79 Manager/native chat tests, and native `test-server-ipc` 1/1. The user also confirmed the Context Management Advanced Settings group is visible and configured.

Remaining Group G work is live managed-mode inference under context pressure, including multiple real Tool rounds and inspection of Context diagnostics.

### Group G Settings visibility correction (2026-12-22)

During live-test preparation, the user reported that the Context policy fields were not available in WebUI. Inspection found the configuration model and inventory already defined all four fields as restart-required settings, but `renderAdvancedConfig()` filtered out the entire `Context Management` group.

Fixed by adding `Context Management` to the Advanced Settings group allow-list. The existing generic enum/numeric editors and persistent override endpoint handle these fields; changing them remains restart-required. Added a WebUI regression test to prevent the group from disappearing again.

Commits:
- `dfc17f5729ad622e2e219be1f4d83c0a53704d8b` — expose Context Management in Advanced Settings.
- `f065116ee045da5c0da5cac53ca8a5dc41247cb0` — add visibility regression coverage.
- `8dba28e347d30abad36827c734b5fe93f9367856` — assert restart-required Context settings use the persistent editor path.

User verification of the WebUI change is pending. The live managed-mode test has not started.

### Group G automated regression checkpoint (2026-12-22)

The user ran the expanded Python regression command:

```bash
.venv/bin/python -m pytest -q \
    tests/test_context_event_executor.py \
    tests/test_context_policy.py \
    tests/test_context_session.py \
    tests/test_context_ipc_transport.py \
    tests/test_worker_ipc.py \
    tests/test_worker_turn_dispatch.py \
    tests/test_config_persistence.py \
    tests/test_conversation_database.py \
    tests/test_conversation_attachments.py \
    tests/test_conversation_branching.py \
    tests/test_conversation_api.py
```

Result: **259 passed in 54.65s**.

The user also rebuilt and ran the native IPC regression:

```bash
cmake --build build-cuda --target test-server-ipc -j2 &&
ctest --test-dir build-cuda -R '^test-server-ipc

The user explicitly accepted Group F after reviewing the implementation findings. Group F is closed.

Group G verification is complete. The live checks deliberately separated ordinary historical compaction from active-turn Tool-result growth: a real Tool-assisted turn completed, and a subsequent ordinary-text turn successfully compacted that completed Tool exchange as history. This verifies Tool-history eligibility without requiring P8.5 to summarize active-turn Tool results.

The shipped template now defaults to `managed` following the completed Group G runtime verification and Group H review. Explicit `pass_through` remains available for compatibility. Existing user configuration overrides are not rewritten by this template change.

### Group F implementation and focused verification checkpoint (2026-12-22)

Group F coverage is complete. The user ran the focused suite and confirmed **168 passed in 109.58s**:

```bash
.venv/bin/python -m pytest -q \
    tests/test_context_policy.py \
    tests/test_context_session.py \
    tests/test_worker_turn_dispatch.py \
    tests/test_conversation_api.py \
    tests/test_manager_parallel_inference.py \
    tests/test_context_event_executor.py \
    tests/test_context_ipc_transport.py
```

The focused suite covers policy arithmetic and invalid inputs, exact-fit acceptance, oldest-first pair removal, persisted Tool-protocol ownership, multi-stage Tool continuation, pinned policy/source state, multimodal model-position accounting, mandatory-content failure, canonical DB/attachment immutability, retry/edit/branch preparation, concurrent session isolation, Worker cleanup on return/error/cancellation/shutdown, and pass-through/fail-closed behavior.

The implementation review checked:
- Candidate compaction removes only canonical-history entries owned by the selected complete pair; it does not mutate the pinned source manifest or stored conversation.
- Retained active-turn provenance is reindexed after removals, matching native's absolute message_index validation.
- Each validation uses fresh native measurements; one pair is removed per revision, with the candidate revision advanced atomically before native route re-entry.
- Session policy and source identity remain pinned across sequential Tool stages, and session state is released at the logical-turn boundary.
- Session storage is keyed by turn_id and guarded by a re-entrant lock; detached copies prevent callers from mutating retained state.
- The Worker attaches content-free diagnostics before cleanup and retains typed Context failures, including cancellation paths.

No blocking implementation issue was found in this review. Group F implementation review found no blocking issue. The user explicitly accepted Group F on 2026-12-22. **Group G user-run verification is now in progress; Group H has not started.**

### Group D implementation checkpoint (2026-12-22)

Application repository `napolonia/betterVRAMd`, branch `vmm-sleep-wake`:

- `vramd/worker/context_policy.py` validates the native measurements and calculates the usable input budget using the approved per-slot formula. The safety margin rounds upward to whole model positions.
- `model_position_count` is the candidate cost for both text and multimodal requests. `server_token_count` is validated but never substituted for model positions.
- The policy walks the pinned source manifest in canonical order and selects the oldest complete eligible user/assistant pair still present in the candidate. A pair is removable only when the assistant outcome is `completed`; current-user rows and incomplete exchanges are retained.
- All candidate components with either selected canonical message ID are removed together, including persisted Tool protocol entries owned by the assistant row. Request instructions, current user, active-turn additions, newer turns and source manifest remain unchanged.
- `protect_recent` excludes the configured latest completed exchanges from removal. If mandatory and protected content still exceeds budget, validation returns `context_budget_exceeded` before native task submission.
- One pair is removed per validation cycle. Native reruns the full route and the next validation uses the fresh measurement and incremented revision. This gives natural finite progress without an arbitrary Tool-round cap.
- Managed policy settings are passed from Worker config and copied into the logical-turn session at the first stage; Tool continuation stages reuse those pinned values.
- Native IPC now accepts the three typed policy error codes and preserves optional numeric details.

Native repository `napolonia/llama.cpp`, branch `bettervramd-vmm`:
- Extended the native typed Context error allowlist for `context_measurement_invalid`, `context_budget_exceeded` and `context_policy_unavailable`.
- Added IPC regression coverage that round-trips all three typed policy failures, including structured numeric diagnostics.

Commits:
- Application `8f21afa62de0d797b1b6f4f13fc8727be6a99747` — deterministic budget/compaction primitives.
- Application `fc57a2412da858ffa8acf3ae9d4526f76d9cfb09` — managed session budget decisions and revision replacement.
- Application `f2d44fddec819cf3c4b043c862da8cc54d0db3d5` — preserve policy state across native stages.
- Application `5e9d3e11024c9f7454fa6521a98f194d3a8b400e` — Worker config wiring.
- Application `ce9e78351c3b9ce9978f1dfaec5dc2614c24a187` — policy and compaction regression tests.
- Application `73ed775ebf0275c015dcdacd3533332c3fbbc3ea` — update session tests for active budget decisions.
- Application `1994586cca543f0201f6a90f09c34a8a46ecd9c0` — verify Worker policy settings are pinned.
- Application `22eccd09a8445bfc2b41bd23107ffc722ca6f092` — cover repeated one-turn-per-revision compaction and retention of incomplete exchanges.
- Application `6a046e352d2b3adf5063abe473d71bcc36796020` — update managed session module description.
- Native `2e589320295c2f1b34fe16b48de8115a7466fb3f` — allow typed managed policy failure codes.
- Native `b9cebeda79717633e1447e5eceb92a06d51ab76d` — test native IPC acceptance of policy failure codes.
- Native `0da41d448be08dfc4b151dba6e213dd906328e68` — include array support for native error-code test.

- Native `4a5a2b2494d75393d2f9891d6e61eff4cd10bb6e` — preserve structured numeric details when converting a managed Context failure into the terminal native IPC error.
- Native `b9de1315182e73f1effa88788d113348b3d995aa` — verify the native terminal error retains all budget diagnostics.
- Application `98a2c8f618c86a9d275531dceacfe30765c59a74` — preserve structured details on `WorkerIPCRemoteError`.
- Application `9d7a19be3eed49bbdd0a825189b3ff020761316a` — cover structured Worker IPC failure detail preservation.
- Application `2025a40105898a3fa1cc9c75cf9b51abca14ba05` — import the copy helper used to detach IPC error details.

**User-run focused verification (2026-12-22, before the diagnostics-preservation review fix):**
- Application: `tests/test_context_policy.py tests/test_context_session.py tests/test_worker_turn_dispatch.py tests/test_context_ipc_transport.py` — **44 passed in 1.32s**.
- Native: `test-server-ipc` — **1/1 passed in 3.04s**.

**Implementation review finding and correction:** The native dispatcher validated the typed policy error but reconstructed its terminal error from only `code` and `message`, dropping the numeric `details` object. The native error builder now carries validated structured details through the terminal response, with regression coverage. The Python Worker IPC client now preserves those details on `WorkerIPCRemoteError` rather than discarding them at the process boundary.

**User-run focused verification after the review correction (2026-12-22):**
- Application: `tests/test_context_policy.py tests/test_context_session.py tests/test_worker_turn_dispatch.py tests/test_context_ipc_transport.py tests/test_worker_ipc.py` — **76 passed in 6.97s**.
- Native: `test-server-ipc` — **1/1 passed in 3.59s**.

**Review disposition:** The diagnostic-loss finding is resolved and covered at both native terminal-response and Python Worker IPC boundaries. The native typed-error validator accepts the exact numeric fields emitted by the managed policy and preserves their values. The P8.5 managed persistent model-turn contract requires a positive request `max_tokens`; native's general `n_predict = -1` sentinel is not valid for this managed path, so rejecting it in the policy measurement validator is intentional. The persistent API request path was audited in Group A and supplies a positive limit.

Group D implementation review is complete. Groups A-D are complete and user-verified. The shipped template remains `pass_through`; managed mode stays opt-in until the remaining P8.5 groups and end-to-end verification are complete.

### Group E implementation checkpoint (2026-12-22)

- The approved settings were already present in the validated Pydantic config, TOML mapping, and Advanced Settings inventory from the earlier configuration-contract work. Their descriptions now explain managed budgeting/compaction, pass-through compatibility, restart requirements, the 5% per-slot margin, and both retention modes.
- `config/default.toml` remains explicitly `management_mode = "pass_through"`. Its comments now describe the compatibility mode and make clear that managed mode remains opt-in until complete P8.5 verification.
- `ManagedContextSessionStore` now produces a content-free request diagnostic summary: policy mode/settings, stage and revision counts, compacted turn/message counts, and the final stage's native measurements and usable budget. It does not expose message content, message IDs, source manifest, or internal Context events.
- `WorkerProcess.run_model_turn()` attaches the summary to successful native turn responses. On terminal failure it attaches the summary and safe typed error diagnostics to the raised exception before releasing the session.
- Manager carries diagnostics through `InferenceResult` for successful and failed requests. The existing queue/request API serializes the result dataclass, so diagnostics remain attached to the request record rather than entering the public turn-event stream. Cancellation and keyboard interruption now preserve Worker-attached Context diagnostics in the cancelled request result.
- The Request details panel now shows outcome, stage/revision counts, compaction counts, selected retention policy, safety margin, final-stage model positions/capacity/output reserve, modality/MTMD accounting, and typed Context failure code where present.
- Tests cover content-free session diagnostics, Worker success/failure propagation, Manager retention on completed/failed/cancelled requests, Advanced Settings descriptions, and Request details rendering. Review found that Manager's `InferenceCancelledError` and `KeyboardInterrupt` branches did not copy diagnostics attached by `WorkerProcess`; both are fixed and covered by regression tests.

Commits:
- `fc8e37521bf5b9c2c45fb38f76260842e238fd39` — session diagnostic summary.
- `631a29a6fbedba37fc798ccffa2bbe0dc5b307d5` — attach diagnostics to Worker success/error outcomes.
- `a9dd2dbf45a48094068f285e1a638bf554fe384e` — carry diagnostics in `InferenceResult`.
- `f85b2bede96ce4dc2094cb7d5bd4b881602ffd7a` — preserve diagnostics on Manager completed/failed requests.
- `099ad0ac3cef424552d2fa8e42c8971df5644d6d` — show Context diagnostics in Request details.
- `bf81b1eb069cce5caea40fd9bb80dfd4e6894367` — clarify Advanced Settings descriptions.
- `88535029d3f08278f3d27e33972d594f7aaf84b2` — clarify shipped template comments.
- `0127ef8989b61549ab17ae351abdfa62f42a8556` — content-free session diagnostic test.
- `7519e8958a8a791ade40aed7ff722bb8118d4c57` — Worker success/failure diagnostic tests.
- `b72f15a60f354c23ee2f75b10951ffeab819fd03` — Manager completed-request diagnostic test.
- `9719197c64553ac8058aa0a83e352f5f0c8fd8f9` — Manager failed-request diagnostic test.
- `149cba75c754f40149a8dbce597c100741bb09f0` — Advanced Settings description tests.
- `4bd0cf54fcfcba72ac6b0974a56f2527899bccde` — Request details rendering test.
- `d31030b25761187cf5bb26360b1ae4893c72bff4` — distinguish Context policy rejection from unrelated inference failure.
- `7a3957314973a506cdcc6af7f2f0ad20bbef7639` — report accepted/rejected/not-completed policy outcome from Worker session state.
- `b6526e8b60c26c237b89bd9c39d251cab379db38` — assert typed Context rejection outcome in Worker tests.
- `2b80c2618af9931ccfbab3db38649e5300e83da5` — display distinct Context policy outcome labels.
- `ad774595748743ecd0279e6b0f004249fd2b8313` — use rejected outcome in failed-request diagnostic test.
- `33875d8155301ee273b36b046d99ebef490ffe6c` — cover native route failure before Context validation.
- `a9970393b0d65f1d85ad8b7f86ae99f123b310d3` — include server token-list accounting in Request details.
- `511b10c284390f5ebbe6f83fe1e80ba11d7f901c` — cover Context outcome labels and token metrics in UI test.
- `f9320a21fe5a7d75d135aa9675695c00b154ab64` — verify policy settings remain pinned across Tool continuation stages.
- `572c8bf269e027405f6efb34dede7cf0e0816d27` — retain typed Context errors even if preparation failed before session creation.
- `387940d75f2da26d9d4f66655c872d9a1a70f0d1` — cover typed prepare failure without session state.
- `ab803d87fcaadc82309cbe32c7331e839f2a76f5` — preserve typed remote error code/details through the llama.cpp backend wrapper.
- `c2515f483e4c18fdb9f25b7169e6772b060481b5` — verify typed Context failure propagation through the backend wrapper.
- `3be3828bd05be0a3022bcd1b1571eb272b782622` — clarify that compaction omits canonical history from the request only.
- `1cab98a4649a6b2c52eb409d9ac9878b4cb397aa` — cover request-only compaction wording in the UI test.
- `94aafeed482d713a6d208b8238249768ad50966b` — retain Worker-attached Context diagnostics on the Manager cancellation path.
- `0ff525e163ea02195e3a9da08a0f3a9cb8c70259` — cover Context diagnostics on cancelled native requests.
- `5b2815bb089e48ea3bc3cf24120fec511778f807` — retain Worker-attached Context diagnostics on the Manager keyboard-interruption path.
- `d0927dbfdcbc39c8f82d930776cc0bb8012bac4c` — cover Context diagnostics on interrupted native requests.
- `41b5e86be2080f707c3849f9ebf8054dfaff9510` — make the cancellation diagnostics test request cancellation through the Manager API before simulating the backend acknowledgement.

**User-run verification (2026-12-22):**
- `.venv/bin/python -m pytest -q tests/test_context_session.py tests/test_worker_turn_dispatch.py tests/test_manager_parallel_inference.py tests/test_config_persistence.py tests/test_llama_cpp_chat.py` — **114 passed in 2.38s**.
- `node --test tests/test_webui_chat_interactions.js` — **71 passed**; `node --check vramd/web/app.js` passed.
- The cancellation-path fix and its new Manager regression test were added after those runs.

**Final review-fix verification (user-run, 2026-12-22):**
- `.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py` — **30 passed in 1.06s**.

No builds or tests have been run by the assistant. Group E implementation review and user acceptance are complete. Group F regression coverage is in progress; Groups G-H remain untouched.

### Group F implementation checkpoint (2026-12-22)

Group E was explicitly accepted by the user. Group F coverage work has started; no Group G verification or Group H review has begun.

A coverage review found an implementation defect in `revised_candidate_without_turn()`: when oldest canonical history was removed, `active_turn_addition.message_index` retained its old array index. Native candidate validation requires this field to equal the entry's index in the revised candidate. The compaction helper now reindexes retained active-turn provenance while leaving its message content, Tool-call identities, request instructions, canonical source positions and source manifest unchanged.

Focused regression coverage added or strengthened:
- Initial exact-budget acceptance now asserts revision remains zero and the candidate/provenance remain unchanged.
- Oldest-first removal now proves persisted Tool protocol belonging to a newer assistant turn remains verbatim while the older owner's protocol is removed.
- Safety-margin rounding, invalid margin values, output reservation and the non-double-counted reasoning-budget contract.
- Re-budgeting across multiple Tool continuation stages using the same pinned source, including active-turn provenance index shifts.
- Canonical conversation rows, persisted Tool protocol and attachment bytes remain unchanged after request-only compaction.
- Worker session cleanup on cancellation.
- The shared queued-context preparation path is exercised for retry/regenerate, edited and branched turns.

Commits:
- Application `70aa8ca7b16356917aad38e2c4053184d48c8121` — reindex active-turn provenance after compaction.
- Application `444af81e35bb3fa981f6a233c67f3ccfcc02c3d2` — clarify the compaction helper's provenance reindexing contract.
- Application `aff328a11cca91a172476bed6b2a80e5e96e416e` — add arithmetic, Tool continuation, protocol ownership and exact-boundary coverage.
- Application `989ef41ee4bd12391325acb8c6e964921318855d` — assert active-turn provenance indices follow compacted candidates.
- Application `d35201cb0372e8f17e1cc4f46e25638282090109` — separate safety-margin and measurement parametrization.
- Application `736fd24d24f5787d91bb1d2fd4622bdcae75253c` — verify canonical conversation and attachment data remain unchanged.
- Application `751ecafafdd97327f562b1adc83b8fdc7305d606` — cover Worker session cleanup on cancellation.
- Application `002211f25fe0059f428406b4565e0d1e5fa418b6` — cover Context preflight input for retry/regenerate.
- Application `d3bb923999034441c83670f45b27b27f737aa335` — cover Context preflight input for edited and branched turns.

**User verification pending.** No builds or tests have been run by the assistant. Groups G-H remain untouched.

## 8. Current checkpoint

The initial P8.5 foundation checkpoint was reviewed and user-verified on 2026-12-22. The focused tests and live runs establish a working base for subsequent Context Management design/implementation slices. They do not close the broader Context Management effort. Active-turn growth, Tool-result handling and any future summarization/reduction policy require their own design decisions and verification.

### Group C implementation checkpoint (2026-12-22)

Application repository `napolonia/betterVRAMd`, branch `vmm-sleep-wake`:

- `vramd/worker/context_session.py` introduces `ManagedContextSessionStore`, keyed by logical `turn_id`. It retains detached candidate messages/provenance, pinned source manifest and conversation identity, instructions, request configuration, dependencies, current stage/revision and latest native measurements.
- The store checks that Tool continuation stages retain the same pinned source and advance the stage sequence exactly once. New stages start at revision zero.
- Validation must match the native request, current stage and candidate revision. Until Group D installs budgeting/compaction, managed validation fails closed with `context_policy_unavailable`; it never silently behaves as pass-through.
- `replace_candidate()` atomically replaces aligned messages/provenance and advances one revision, rejecting stale stage/revision updates. Group D will call it when producing `revise`.
- `WorkerProcess` selects this handler only when explicitly configured as `managed`. The shipped `config/default.toml` remains `pass_through` until the policy is implemented and verified. Explicit handler injection still overrides config selection.
- `run_model_turn()` releases the matching turn session in `finally`, covering normal completion, native terminal errors, cancellation and raised exceptions. Worker clear/shutdown clears any remaining sessions.
- Config schema/inventory now recognizes `managed`; the existing pass-through and fail-closed semantics remain unchanged.
- Focused tests added for per-turn isolation, source pinning, stage sequencing, revision atomicity, Tool continuation, cleanup and config/Worker selection.

Commits:
- `9f9f59847a1e2ea688690688e9918dfc0a0a0e3f` — managed per-turn session store.
- `3b30db7a83c6f7cba3fd708a11d78951f3a69494` — Worker wiring and logical-turn cleanup.
- `9968552d458f2839d520e012eca83ca3913612ee` — managed config mode.
- `4907c1b7fc155b98aa876dee4554995fd9ff946a` — session lifecycle tests.
- `c127547ee17ce18f5ab20abd12c2f5c982672fdf` — Worker mode selection and cleanup tests.
- `7036a4d66e5695c765e1feca60cc1d5f772818e5` — config inventory test update.
- `ec0cf7924d7ebd8b74ebcbb9ba698a8f9d673022` — pin session to the native model-turn request identity.
- `1b8bd4e57be1b9113d4cd390b97c3d8ca0ec90cb` — assert request-ID correlation and mismatch rejection.
- `93231c599e9cf82540a885cf7681b489ac86cad5` — verify Worker reset/shutdown clears residual session state.
- `ecf478b75a81c76dd3a9035bf13bb23dcf046580` — fail closed while managed policy is not yet implemented.
- `3e877f3e23cdabab47048324713794e858930526` — assert the pre-policy managed decision is typed failure.
- `0d0e0849da3549a31b9c9d0b676bd441bacc3f94` — make the Advanced Settings description explicit that managed mode currently fails closed.
- `6410ffa92fbad445a687b7c3e7ee51de8ee2a472` — correct the missing-array test fixture so it tests a genuinely absent candidate array.
- `144bdb1af9893d6149942a4b6ca768c17118df85` — isolate Worker session cleanup test from the fixture's minimal executor stub.
- `fa716866d4e2fa77bfb7d26cb95e88e27dddfa05` — add validated Context policy settings to the config schema and inventory mapping.
- `188992ecbe02bcf765e74430d4d1a5ddffe59ede` — add approved Context policy defaults to `config/default.toml`.
- `833d55be91634c45719cdd38eaf9c56c8f28dc0b` — test persistence, Advanced Settings inventory and policy-setting bounds.
- `cbf4c99b996c72034adad3e418958a8bba1d901c` — reject boolean values for the numeric safety-margin setting.
- `bee44c69ee0962d5946d8d33d3c5c373ea8f9c3e` — cover boolean rejection in config tests.

**Group B user-run verification (2026-12-22):** `.venv/bin/python -m pytest -q tests/test_config_persistence.py -k context` — **1 passed, 13 deselected in 1.22s**.

**Verification requested from user:**

```bash
.venv/bin/python -m pytest -q \\
  tests/test_context_session.py \\
  tests/test_context_event_executor.py \\
  tests/test_worker_turn_dispatch.py \\
  tests/test_config_persistence.py
```

Group C user-run focused verification (2026-12-22): `.venv/bin/python -m pytest -q tests/test_context_session.py tests/test_context_event_executor.py tests/test_worker_turn_dispatch.py tests/test_config_persistence.py` — **41 passed in 0.73s**. No builds or tests have been run by the assistant. Do not select `managed` in the live user config yet; it deliberately fails closed with `context_policy_unavailable` until Group D implements budgeting/compaction.

 --output-on-failure
```

Result: build completed and **1/1 test-server-ipc passed in 5.40s**.

Group G items 1 and 2 are complete. Targeted native-turn/Tool continuation checks and live managed-mode runtime verification remain.

### Group F acceptance and Group G handoff (2026-12-22)

The user explicitly accepted Group F after reviewing the implementation findings. Group F is closed.

Group G is now active. Its verification is split into:
1. Focused Python Context executor/Worker/config/database/conversation tests.
2. Native `test-server-ipc` build and CTest regression.
3. Targeted API/conversation tests for the persistent native request path and resumed Tool turns.
4. Live managed-mode checks with a deliberately small effective context: a long ordinary chat and multiple real Tool rounds. Confirm the policy compacts before native hard context overflow while Tool behavior remains intact.

The shipped template remains `pass_through` until Group G runtime verification and Group H final review/closeout are complete. Runtime testing must explicitly select `managed` in the user's live config/Advanced Settings and restart the Worker. Do not change the template default yet.

### Group F implementation and focused verification checkpoint (2026-12-22)

Group F coverage is complete. The user ran the focused suite and confirmed **168 passed in 109.58s**:

```bash
.venv/bin/python -m pytest -q \
    tests/test_context_policy.py \
    tests/test_context_session.py \
    tests/test_worker_turn_dispatch.py \
    tests/test_conversation_api.py \
    tests/test_manager_parallel_inference.py \
    tests/test_context_event_executor.py \
    tests/test_context_ipc_transport.py
```

The focused suite covers policy arithmetic and invalid inputs, exact-fit acceptance, oldest-first pair removal, persisted Tool-protocol ownership, multi-stage Tool continuation, pinned policy/source state, multimodal model-position accounting, mandatory-content failure, canonical DB/attachment immutability, retry/edit/branch preparation, concurrent session isolation, Worker cleanup on return/error/cancellation/shutdown, and pass-through/fail-closed behavior.

The implementation review checked:
- Candidate compaction removes only canonical-history entries owned by the selected complete pair; it does not mutate the pinned source manifest or stored conversation.
- Retained active-turn provenance is reindexed after removals, matching native's absolute message_index validation.
- Each validation uses fresh native measurements; one pair is removed per revision, with the candidate revision advanced atomically before native route re-entry.
- Session policy and source identity remain pinned across sequential Tool stages, and session state is released at the logical-turn boundary.
- Session storage is keyed by turn_id and guarded by a re-entrant lock; detached copies prevent callers from mutating retained state.
- The Worker attaches content-free diagnostics before cleanup and retains typed Context failures, including cancellation paths.

No blocking implementation issue was found in this review. Group F implementation review found no blocking issue. The user explicitly accepted Group F on 2026-12-22. **Group G user-run verification is now in progress; Group H has not started.**

### Group D implementation checkpoint (2026-12-22)

Application repository `napolonia/betterVRAMd`, branch `vmm-sleep-wake`:

- `vramd/worker/context_policy.py` validates the native measurements and calculates the usable input budget using the approved per-slot formula. The safety margin rounds upward to whole model positions.
- `model_position_count` is the candidate cost for both text and multimodal requests. `server_token_count` is validated but never substituted for model positions.
- The policy walks the pinned source manifest in canonical order and selects the oldest complete eligible user/assistant pair still present in the candidate. A pair is removable only when the assistant outcome is `completed`; current-user rows and incomplete exchanges are retained.
- All candidate components with either selected canonical message ID are removed together, including persisted Tool protocol entries owned by the assistant row. Request instructions, current user, active-turn additions, newer turns and source manifest remain unchanged.
- `protect_recent` excludes the configured latest completed exchanges from removal. If mandatory and protected content still exceeds budget, validation returns `context_budget_exceeded` before native task submission.
- One pair is removed per validation cycle. Native reruns the full route and the next validation uses the fresh measurement and incremented revision. This gives natural finite progress without an arbitrary Tool-round cap.
- Managed policy settings are passed from Worker config and copied into the logical-turn session at the first stage; Tool continuation stages reuse those pinned values.
- Native IPC now accepts the three typed policy error codes and preserves optional numeric details.

Native repository `napolonia/llama.cpp`, branch `bettervramd-vmm`:
- Extended the native typed Context error allowlist for `context_measurement_invalid`, `context_budget_exceeded` and `context_policy_unavailable`.
- Added IPC regression coverage that round-trips all three typed policy failures, including structured numeric diagnostics.

Commits:
- Application `8f21afa62de0d797b1b6f4f13fc8727be6a99747` — deterministic budget/compaction primitives.
- Application `fc57a2412da858ffa8acf3ae9d4526f76d9cfb09` — managed session budget decisions and revision replacement.
- Application `f2d44fddec819cf3c4b043c862da8cc54d0db3d5` — preserve policy state across native stages.
- Application `5e9d3e11024c9f7454fa6521a98f194d3a8b400e` — Worker config wiring.
- Application `ce9e78351c3b9ce9978f1dfaec5dc2614c24a187` — policy and compaction regression tests.
- Application `73ed775ebf0275c015dcdacd3533332c3fbbc3ea` — update session tests for active budget decisions.
- Application `1994586cca543f0201f6a90f09c34a8a46ecd9c0` — verify Worker policy settings are pinned.
- Application `22eccd09a8445bfc2b41bd23107ffc722ca6f092` — cover repeated one-turn-per-revision compaction and retention of incomplete exchanges.
- Application `6a046e352d2b3adf5063abe473d71bcc36796020` — update managed session module description.
- Native `2e589320295c2f1b34fe16b48de8115a7466fb3f` — allow typed managed policy failure codes.
- Native `b9cebeda79717633e1447e5eceb92a06d51ab76d` — test native IPC acceptance of policy failure codes.
- Native `0da41d448be08dfc4b151dba6e213dd906328e68` — include array support for native error-code test.

- Native `4a5a2b2494d75393d2f9891d6e61eff4cd10bb6e` — preserve structured numeric details when converting a managed Context failure into the terminal native IPC error.
- Native `b9de1315182e73f1effa88788d113348b3d995aa` — verify the native terminal error retains all budget diagnostics.
- Application `98a2c8f618c86a9d275531dceacfe30765c59a74` — preserve structured details on `WorkerIPCRemoteError`.
- Application `9d7a19be3eed49bbdd0a825189b3ff020761316a` — cover structured Worker IPC failure detail preservation.
- Application `2025a40105898a3fa1cc9c75cf9b51abca14ba05` — import the copy helper used to detach IPC error details.

**User-run focused verification (2026-12-22, before the diagnostics-preservation review fix):**
- Application: `tests/test_context_policy.py tests/test_context_session.py tests/test_worker_turn_dispatch.py tests/test_context_ipc_transport.py` — **44 passed in 1.32s**.
- Native: `test-server-ipc` — **1/1 passed in 3.04s**.

**Implementation review finding and correction:** The native dispatcher validated the typed policy error but reconstructed its terminal error from only `code` and `message`, dropping the numeric `details` object. The native error builder now carries validated structured details through the terminal response, with regression coverage. The Python Worker IPC client now preserves those details on `WorkerIPCRemoteError` rather than discarding them at the process boundary.

**User-run focused verification after the review correction (2026-12-22):**
- Application: `tests/test_context_policy.py tests/test_context_session.py tests/test_worker_turn_dispatch.py tests/test_context_ipc_transport.py tests/test_worker_ipc.py` — **76 passed in 6.97s**.
- Native: `test-server-ipc` — **1/1 passed in 3.59s**.

**Review disposition:** The diagnostic-loss finding is resolved and covered at both native terminal-response and Python Worker IPC boundaries. The native typed-error validator accepts the exact numeric fields emitted by the managed policy and preserves their values. The P8.5 managed persistent model-turn contract requires a positive request `max_tokens`; native's general `n_predict = -1` sentinel is not valid for this managed path, so rejecting it in the policy measurement validator is intentional. The persistent API request path was audited in Group A and supplies a positive limit.

Group D implementation review is complete. Groups A-D are complete and user-verified. The shipped template remains `pass_through`; managed mode stays opt-in until the remaining P8.5 groups and end-to-end verification are complete.

### Group E implementation checkpoint (2026-12-22)

- The approved settings were already present in the validated Pydantic config, TOML mapping, and Advanced Settings inventory from the earlier configuration-contract work. Their descriptions now explain managed budgeting/compaction, pass-through compatibility, restart requirements, the 5% per-slot margin, and both retention modes.
- `config/default.toml` remains explicitly `management_mode = "pass_through"`. Its comments now describe the compatibility mode and make clear that managed mode remains opt-in until complete P8.5 verification.
- `ManagedContextSessionStore` now produces a content-free request diagnostic summary: policy mode/settings, stage and revision counts, compacted turn/message counts, and the final stage's native measurements and usable budget. It does not expose message content, message IDs, source manifest, or internal Context events.
- `WorkerProcess.run_model_turn()` attaches the summary to successful native turn responses. On terminal failure it attaches the summary and safe typed error diagnostics to the raised exception before releasing the session.
- Manager carries diagnostics through `InferenceResult` for successful and failed requests. The existing queue/request API serializes the result dataclass, so diagnostics remain attached to the request record rather than entering the public turn-event stream. Cancellation and keyboard interruption now preserve Worker-attached Context diagnostics in the cancelled request result.
- The Request details panel now shows outcome, stage/revision counts, compaction counts, selected retention policy, safety margin, final-stage model positions/capacity/output reserve, modality/MTMD accounting, and typed Context failure code where present.
- Tests cover content-free session diagnostics, Worker success/failure propagation, Manager retention on completed/failed/cancelled requests, Advanced Settings descriptions, and Request details rendering. Review found that Manager's `InferenceCancelledError` and `KeyboardInterrupt` branches did not copy diagnostics attached by `WorkerProcess`; both are fixed and covered by regression tests.

Commits:
- `fc8e37521bf5b9c2c45fb38f76260842e238fd39` — session diagnostic summary.
- `631a29a6fbedba37fc798ccffa2bbe0dc5b307d5` — attach diagnostics to Worker success/error outcomes.
- `a9dd2dbf45a48094068f285e1a638bf554fe384e` — carry diagnostics in `InferenceResult`.
- `f85b2bede96ce4dc2094cb7d5bd4b881602ffd7a` — preserve diagnostics on Manager completed/failed requests.
- `099ad0ac3cef424552d2fa8e42c8971df5644d6d` — show Context diagnostics in Request details.
- `bf81b1eb069cce5caea40fd9bb80dfd4e6894367` — clarify Advanced Settings descriptions.
- `88535029d3f08278f3d27e33972d594f7aaf84b2` — clarify shipped template comments.
- `0127ef8989b61549ab17ae351abdfa62f42a8556` — content-free session diagnostic test.
- `7519e8958a8a791ade40aed7ff722bb8118d4c57` — Worker success/failure diagnostic tests.
- `b72f15a60f354c23ee2f75b10951ffeab819fd03` — Manager completed-request diagnostic test.
- `9719197c64553ac8058aa0a83e352f5f0c8fd8f9` — Manager failed-request diagnostic test.
- `149cba75c754f40149a8dbce597c100741bb09f0` — Advanced Settings description tests.
- `4bd0cf54fcfcba72ac6b0974a56f2527899bccde` — Request details rendering test.
- `d31030b25761187cf5bb26360b1ae4893c72bff4` — distinguish Context policy rejection from unrelated inference failure.
- `7a3957314973a506cdcc6af7f2f0ad20bbef7639` — report accepted/rejected/not-completed policy outcome from Worker session state.
- `b6526e8b60c26c237b89bd9c39d251cab379db38` — assert typed Context rejection outcome in Worker tests.
- `2b80c2618af9931ccfbab3db38649e5300e83da5` — display distinct Context policy outcome labels.
- `ad774595748743ecd0279e6b0f004249fd2b8313` — use rejected outcome in failed-request diagnostic test.
- `33875d8155301ee273b36b046d99ebef490ffe6c` — cover native route failure before Context validation.
- `a9970393b0d65f1d85ad8b7f86ae99f123b310d3` — include server token-list accounting in Request details.
- `511b10c284390f5ebbe6f83fe1e80ba11d7f901c` — cover Context outcome labels and token metrics in UI test.
- `f9320a21fe5a7d75d135aa9675695c00b154ab64` — verify policy settings remain pinned across Tool continuation stages.
- `572c8bf269e027405f6efb34dede7cf0e0816d27` — retain typed Context errors even if preparation failed before session creation.
- `387940d75f2da26d9d4f66655c872d9a1a70f0d1` — cover typed prepare failure without session state.
- `ab803d87fcaadc82309cbe32c7331e839f2a76f5` — preserve typed remote error code/details through the llama.cpp backend wrapper.
- `c2515f483e4c18fdb9f25b7169e6772b060481b5` — verify typed Context failure propagation through the backend wrapper.
- `3be3828bd05be0a3022bcd1b1571eb272b782622` — clarify that compaction omits canonical history from the request only.
- `1cab98a4649a6b2c52eb409d9ac9878b4cb397aa` — cover request-only compaction wording in the UI test.
- `94aafeed482d713a6d208b8238249768ad50966b` — retain Worker-attached Context diagnostics on the Manager cancellation path.
- `0ff525e163ea02195e3a9da08a0f3a9cb8c70259` — cover Context diagnostics on cancelled native requests.
- `5b2815bb089e48ea3bc3cf24120fec511778f807` — retain Worker-attached Context diagnostics on the Manager keyboard-interruption path.
- `d0927dbfdcbc39c8f82d930776cc0bb8012bac4c` — cover Context diagnostics on interrupted native requests.
- `41b5e86be2080f707c3849f9ebf8054dfaff9510` — make the cancellation diagnostics test request cancellation through the Manager API before simulating the backend acknowledgement.

**User-run verification (2026-12-22):**
- `.venv/bin/python -m pytest -q tests/test_context_session.py tests/test_worker_turn_dispatch.py tests/test_manager_parallel_inference.py tests/test_config_persistence.py tests/test_llama_cpp_chat.py` — **114 passed in 2.38s**.
- `node --test tests/test_webui_chat_interactions.js` — **71 passed**; `node --check vramd/web/app.js` passed.
- The cancellation-path fix and its new Manager regression test were added after those runs.

**Final review-fix verification (user-run, 2026-12-22):**
- `.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py` — **30 passed in 1.06s**.

No builds or tests have been run by the assistant. Group E implementation review and user acceptance are complete. Group F regression coverage is in progress; Groups G-H remain untouched.

### Group F implementation checkpoint (2026-12-22)

Group E was explicitly accepted by the user. Group F coverage work has started; no Group G verification or Group H review has begun.

A coverage review found an implementation defect in `revised_candidate_without_turn()`: when oldest canonical history was removed, `active_turn_addition.message_index` retained its old array index. Native candidate validation requires this field to equal the entry's index in the revised candidate. The compaction helper now reindexes retained active-turn provenance while leaving its message content, Tool-call identities, request instructions, canonical source positions and source manifest unchanged.

Focused regression coverage added or strengthened:
- Initial exact-budget acceptance now asserts revision remains zero and the candidate/provenance remain unchanged.
- Oldest-first removal now proves persisted Tool protocol belonging to a newer assistant turn remains verbatim while the older owner's protocol is removed.
- Safety-margin rounding, invalid margin values, output reservation and the non-double-counted reasoning-budget contract.
- Re-budgeting across multiple Tool continuation stages using the same pinned source, including active-turn provenance index shifts.
- Canonical conversation rows, persisted Tool protocol and attachment bytes remain unchanged after request-only compaction.
- Worker session cleanup on cancellation.
- The shared queued-context preparation path is exercised for retry/regenerate, edited and branched turns.

Commits:
- Application `70aa8ca7b16356917aad38e2c4053184d48c8121` — reindex active-turn provenance after compaction.
- Application `444af81e35bb3fa981f6a233c67f3ccfcc02c3d2` — clarify the compaction helper's provenance reindexing contract.
- Application `aff328a11cca91a172476bed6b2a80e5e96e416e` — add arithmetic, Tool continuation, protocol ownership and exact-boundary coverage.
- Application `989ef41ee4bd12391325acb8c6e964921318855d` — assert active-turn provenance indices follow compacted candidates.
- Application `d35201cb0372e8f17e1cc4f46e25638282090109` — separate safety-margin and measurement parametrization.
- Application `736fd24d24f5787d91bb1d2fd4622bdcae75253c` — verify canonical conversation and attachment data remain unchanged.
- Application `751ecafafdd97327f562b1adc83b8fdc7305d606` — cover Worker session cleanup on cancellation.
- Application `002211f25fe0059f428406b4565e0d1e5fa418b6` — cover Context preflight input for retry/regenerate.
- Application `d3bb923999034441c83670f45b27b27f737aa335` — cover Context preflight input for edited and branched turns.

**User verification pending.** No builds or tests have been run by the assistant. Groups G-H remain untouched.

## 8. Current checkpoint

Groups A-F and the Group B contract are complete, reviewed and user-verified; Groups E and F were explicitly accepted on 2026-12-22. Group G user-run verification is in progress. Group H remains untouched.

### Group C implementation checkpoint (2026-12-22)

Application repository `napolonia/betterVRAMd`, branch `vmm-sleep-wake`:

- `vramd/worker/context_session.py` introduces `ManagedContextSessionStore`, keyed by logical `turn_id`. It retains detached candidate messages/provenance, pinned source manifest and conversation identity, instructions, request configuration, dependencies, current stage/revision and latest native measurements.
- The store checks that Tool continuation stages retain the same pinned source and advance the stage sequence exactly once. New stages start at revision zero.
- Validation must match the native request, current stage and candidate revision. Until Group D installs budgeting/compaction, managed validation fails closed with `context_policy_unavailable`; it never silently behaves as pass-through.
- `replace_candidate()` atomically replaces aligned messages/provenance and advances one revision, rejecting stale stage/revision updates. Group D will call it when producing `revise`.
- `WorkerProcess` selects this handler only when explicitly configured as `managed`. The shipped `config/default.toml` remains `pass_through` until the policy is implemented and verified. Explicit handler injection still overrides config selection.
- `run_model_turn()` releases the matching turn session in `finally`, covering normal completion, native terminal errors, cancellation and raised exceptions. Worker clear/shutdown clears any remaining sessions.
- Config schema/inventory now recognizes `managed`; the existing pass-through and fail-closed semantics remain unchanged.
- Focused tests added for per-turn isolation, source pinning, stage sequencing, revision atomicity, Tool continuation, cleanup and config/Worker selection.

Commits:
- `9f9f59847a1e2ea688690688e9918dfc0a0a0e3f` — managed per-turn session store.
- `3b30db7a83c6f7cba3fd708a11d78951f3a69494` — Worker wiring and logical-turn cleanup.
- `9968552d458f2839d520e012eca83ca3913612ee` — managed config mode.
- `4907c1b7fc155b98aa876dee4554995fd9ff946a` — session lifecycle tests.
- `c127547ee17ce18f5ab20abd12c2f5c982672fdf` — Worker mode selection and cleanup tests.
- `7036a4d66e5695c765e1feca60cc1d5f772818e5` — config inventory test update.
- `ec0cf7924d7ebd8b74ebcbb9ba698a8f9d673022` — pin session to the native model-turn request identity.
- `1b8bd4e57be1b9113d4cd390b97c3d8ca0ec90cb` — assert request-ID correlation and mismatch rejection.
- `93231c599e9cf82540a885cf7681b489ac86cad5` — verify Worker reset/shutdown clears residual session state.
- `ecf478b75a81c76dd3a9035bf13bb23dcf046580` — fail closed while managed policy is not yet implemented.
- `3e877f3e23cdabab47048324713794e858930526` — assert the pre-policy managed decision is typed failure.
- `0d0e0849da3549a31b9c9d0b676bd441bacc3f94` — make the Advanced Settings description explicit that managed mode currently fails closed.
- `6410ffa92fbad445a687b7c3e7ee51de8ee2a472` — correct the missing-array test fixture so it tests a genuinely absent candidate array.
- `144bdb1af9893d6149942a4b6ca768c17118df85` — isolate Worker session cleanup test from the fixture's minimal executor stub.
- `fa716866d4e2fa77bfb7d26cb95e88e27dddfa05` — add validated Context policy settings to the config schema and inventory mapping.
- `188992ecbe02bcf765e74430d4d1a5ddffe59ede` — add approved Context policy defaults to `config/default.toml`.
- `833d55be91634c45719cdd38eaf9c56c8f28dc0b` — test persistence, Advanced Settings inventory and policy-setting bounds.
- `cbf4c99b996c72034adad3e418958a8bba1d901c` — reject boolean values for the numeric safety-margin setting.
- `bee44c69ee0962d5946d8d33d3c5c373ea8f9c3e` — cover boolean rejection in config tests.

**Group B user-run verification (2026-12-22):** `.venv/bin/python -m pytest -q tests/test_config_persistence.py -k context` — **1 passed, 13 deselected in 1.22s**.

**Verification requested from user:**

```bash
.venv/bin/python -m pytest -q \\
  tests/test_context_session.py \\
  tests/test_context_event_executor.py \\
  tests/test_worker_turn_dispatch.py \\
  tests/test_config_persistence.py
```

Group C user-run focused verification (2026-12-22): `.venv/bin/python -m pytest -q tests/test_context_session.py tests/test_context_event_executor.py tests/test_worker_turn_dispatch.py tests/test_config_persistence.py` — **41 passed in 0.73s**. No builds or tests have been run by the assistant. Do not select `managed` in the live user config yet; it deliberately fails closed with `context_policy_unavailable` until Group D implements budgeting/compaction.



### Group G live verification and Group H closeout (2026-12-22)

**Ordinary history compaction:** The user first confirmed the 512-position baseline: 204 model positions against a 358 usable budget, with one stage and no revision. After ordinary conversation history accumulated, a request completed after two revisions removed two complete historical turns / four canonical messages. A later request at 213 model positions was accepted without compaction.

**Completed Tool-history compaction:** In a fresh conversation at 2,048 context capacity, the Python-version Tool request completed through two native stages (1,453 final model positions, 1,601 usable, no compaction). The following ordinary-text request, `tell me a joke`, completed after two revisions compacted two historical turns / four canonical messages (210 final model positions, 1,433 usable). The user confirmed the compaction call omits those messages from the request while canonical history remains present.

**Expected active-turn limit:** A separate Tool-assisted weather request at 2,048 capacity compacted one historical turn / two canonical messages, then correctly returned `context_budget_exceeded` because the protected current request and active Tool context still measured 2,153 positions against a 1,762 usable budget. The user confirmed this is expected while P8.5 has no active-turn summarization. This is not a history-compaction defect.

**Automated user-run verification:**
- `.venv/bin/python -m pytest -q tests/test_context_policy.py tests/test_context_session.py tests/test_worker_turn_dispatch.py tests/test_context_ipc_transport.py tests/test_worker_ipc.py` — **76 passed in 6.97s**.
- Native `test-server-ipc` — **1/1 passed in 3.59s**.
- `.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py tests/test_llama_cpp_chat.py` — **79 passed in 0.86s**.
- `.venv/bin/python -m pytest -q tests/test_context_session.py tests/test_worker_turn_dispatch.py tests/test_manager_parallel_inference.py tests/test_config_persistence.py tests/test_llama_cpp_chat.py` — **114 passed**.
- `node --test tests/test_webui_chat_interactions.js` — **71 passed**; `node --check vramd/web/app.js` passed.
- `.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py` — **30 passed in 1.06s** for the final cancellation-diagnostics correction.

**Group H review:** The policy operates only on the detached request candidate/provenance and does not write ConversationDatabase records. Worker session state is keyed by logical turn and released in `run_model_turn()`'s `finally` path. Native Tool continuations retain the pinned source snapshot and add protected active-turn messages. Manager's Tool-turn lease release asks Scheduler whether Sleep is appropriate before forwarding that decision to the Worker. No lifecycle ownership drift was found.

**Review baseline:** application branch `vmm-sleep-wake` at `1265c814315ca46c7bb5dedc17ad270cba43dfae`. The focused test results above are user-run; no tests, builds, model loads or hardware operations were performed by the assistant. The latest full Python/JavaScript baseline predates P8.5 and is not represented as a post-P8.5 full-suite result.

**Template default:** after verification, `config/default.toml` now selects `managed` with the approved 5% margin and maximum-history retention. The Pydantic fallback remains `fail_closed`; explicit `pass_through` remains available. A focused regression asserts the shipped template defaults and should be included in the user's next config-persistence test run.


## 9. Final Strategy 0 reconciliation (2026-12-24)

The implemented trim operation is message-granular, not whole-turn-granular. `choose_oldest_removable_message()` selects one oldest eligible canonical message (or its summary representation) per validation revision. When the selected message owns persisted assistant Tool-protocol components, those components are removed with it. Native formatting and measurement run again after each candidate revision.

For `protect_recent`, the protected newest completed exchanges are identified from the original pinned source manifest; removal still proceeds one message at a time outside those protected groups. The repository template uses `history_retention = "maximum"` and `protected_recent_turns = 0`.

Strategy 3 adds an earlier ephemeral reduction step when its aggregate is present: Context removes the oldest aggregate entry and remeasures. This aggregate-entry removal is always oldest-first and is not filtered by the ordinary `protect_recent` policy; that setting governs subsequent canonical-message trimming. This does not change Strategy 0's canonical-history fallback or mutate database records. See the reconciled P8.6 slice for the combined Strategy 1 + 3 + 0 flow.

The P8.5 foundation was subsequently exercised as part of the full user-run Python suite on 2026-12-24: **2,790 passed in 275.92s**. P8.6 focused Context/Worker/configuration tests passed **77 tests**, and the user confirmed live compaction and summarization behavior.
