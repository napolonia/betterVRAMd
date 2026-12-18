# P6 Section E: Live-model acceptance results

**Status:** Revised live campaign Phases 0–10 are complete. The native Worker Tool path passed live end-to-end scenarios through the WebUI, including Echo Tool dispatch, approval/denial, same-turn continuation, Tool-result correlation/persistence, repeated Tool use, and multiple Tool calls. Qwen3-VL Phase 5 and 6 reruns passed. Model-specific compatibility and response-quality caveats remain recorded below. A deterministic automated mock integration test is a separate coverage gap, not a missing live-model test. Earlier pre-reset attempts remain historical observations under the superseded plan.
**Current next phase:** Add and run the missing native Worker-to-Toolbox-to-Worker integration regression test identified by the targeted boundary review. Original Qwen Instruct Phase 5/6 failures remain preserved as historical results; the fresh Qwen3-VL reruns passed.
**Plan:** docs/P6_SECTION_E_LIVE_TEST_PLAN_TEMP.md
**Branch:** vmm-sleep-wake
**Rule:** This file records observed results only. Do not copy expected outcomes here as if they occurred.

## Campaign reset: 2026-12-17

## Deferred issue: Manager reports Sleep failure after confirmed Worker Sleep

- **Date/time:** 2026-12-17 18:31:52.
- **Model:** `qwen2.5-0.5b-instruct-q4_k_m`.
- **Repeated observations:** 2026-12-17 20:10:28 and 20:14:06 for Qwen Instruct; 20:28:25 and 20:29:24 for Qwen Coder; 20:40:22 after revised Phase 3 request `1655046550847494`; 20:53:31 after Phase 4 Deny request `1655046550847495`; 20:54:51 after Phase 4 controlled-failure request `1655046550847496`; 20:58:26 after Phase 5 Turn 1 request `1655046550847497`; and 20:59:16 after Phase 5 Turn 2 request `1655046550847498`; and 21:03:02 after Phase 6 request `1655046550847499`; and 21:05:07 after the denied Tool call in Phase 7A's first attempt request `1655046550847500`. No matching Manager warning appeared after the clean no-Tool Phase 7A request or after the Phase 7B queue completed. Each warning was associated with a Worker log confirming the CPU-only model was marked sleeping and remained resident in RAM; API state also reported the Worker sleeping.
- **Additional model:** `qwen2.5-coder-3b-instruct-q4_k_m`.
- **Manager warning:**
  ```text
  2026-12-17 18:31:52 WARNING vramd.core.manager: Could not sleep model qwen2.5-0.5b-instruct-q4_k_m after its Tool turn lease ended
  ```
- **Worker confirmation immediately associated with the warning:**
  ```text
  2026-12-17 18:31:52 INFO vramd.worker.process: Worker state changed to sleeping; llama.cpp process retained
  ```
- **Observed discrepancy:** The Worker reports that it changed to `sleeping`, while the Manager emits a warning that it could not sleep the same model after the Tool-turn lease ended. The warning therefore appears inconsistent with the Worker-reported state.
- **Root cause:** `WorkerProcess.sleep_model()` returns `None` after successfully transitioning to `sleeping`; the Manager incorrectly interpreted that return value as a failed Sleep. This produced a false warning despite the Worker confirmation.
- **Fix:** Manager now checks the Worker’s resulting `is_asleep` state after the Sleep call. A focused regression assertion verifies that successful Tool-turn lease release emits no false warning.
- **Status:** FIX IMPLEMENTED; awaiting user WSL validation.
- **Related retained-worker restart root cause:** The readiness-gate change probed the IPC backend before waking a sleeping Worker. When that probe returned false during Sleep 2.0, lifecycle marked the retained Worker unhealthy and unloaded it before trying WAKE, then attempted a fresh worker start. The readiness probe now runs only for already-awake Workers; sleeping Workers are woken first and checked at the final inference dispatch gate.
- **Acceptance condition:** A completed Tool turn leaves the Worker asleep without a false warning; the next inference wakes and reuses the retained process rather than stopping it and starting a replacement.

---

The user directed that Section E restart at Phase 2 because significant implementation changes were made after the earlier live attempts. The revised plan now distinguishes:
- Phase 2: fresh real-model native Tool-call and template baseline.
- Phase 3: browser-owned Chrome Headless WebUI real-live test.
- Phase 4: Deny and controlled Tool-failure continuation.
- **Phase 5: repeated Tool use across separate user turns in the same saved conversation. This is the primary test for the current regression.**
- Phase 6: multiple Tool calls within one logical model turn.
- Phases 7–10: queue/Sleep, CLI parity, history restoration, and cleanup.

### Changes that invalidate the previous Phase 2+ acceptance baseline

The following implementation work occurred after the previous live campaign and must be covered by the new run:
- Streamed WebUI requests now refresh selected conversation history from the database before Worker submission.
- Native assistant Tool-call and matching Tool-result protocol is stored with the completed assistant turn and reconstructed into subsequent inference context.
- Live Tool-event cards are reconciled with persisted results, kept within their owning regenerated assistant attempt, and focused in the chat.
- Approval controls and their styling/visibility were updated.

Relevant known implementation commits include a6845744 (streamed conversation-history refresh), 877c6713 (native Tool protocol persistence), and 72d06d74 (database persistence test contract correction), plus the later WebUI Tool-card/Regenerate/approval UI fixes. The results from before these changes remain useful historical evidence, but they do not establish the behavior of the current code.

At the time of the reset, no revised phase was marked passed. Subsequent revised-phase executions and their evidence are appended under the corresponding headings below.

### Revised campaign status

| Revised phase | Status | Notes |
| --- | --- | --- |
| 0. Environment and baseline inventory | Historical PASS; refresh before new run if runtime/checkout changed | Preserve existing evidence; capture current state before execution. |
| 1. Mock fixture and Tool availability baseline | Historical INCONCLUSIVE for action-level checks | Reconfirm fixture and availability before model tests; do not assume old runtime state. |
| 2. Real-model Tool-call selection and template compatibility | PASS overall; model-specific failures | Qwen Instruct Prompt B produced a genuine native call and completed WebUI approval/result. Qwen Coder Prompt A/B emitted JSON as assistant text, not native calls. Actual llama.cpp template selection remains an inspection gap. |
| 3. Chrome Headless real-live WebUI test | PASS with approval-focus observation | Genuine native Echo call, exact arguments, visible live approval, Allow once, same-turn result/final answer, and post-completion Sleep verified. Approval buttons were visible but none had keyboard focus when the card appeared. |
| 4. Deny and controlled Tool-failure continuation | PASS | Both Deny and actual fixture-controlled failure continued the same Qwen Instruct Worker turn and produced one final answer each. |
| 5. Repeated Tool use across separate turns in the same conversation | FAIL overall; Turn 1 PASS, Turn 2 wrong Tool selected | Turn 2's full first-turn assistant Tool-call/result protocol was reconstructed correctly in order; Qwen selected controlled_failure instead of the requested Echo action. Full evidence below. |
| 6. Multiple Tool calls in one logical turn | Original Qwen Instruct run FAIL; Qwen3-VL rerun PASS | Fresh Qwen3-VL turn emitted Echo and controlled_failure calls, each separately approved; both results correlated to their own call IDs and the final answer reported them accurately. |
| 7. Queue continuation and Sleep ordering | PASS for sequencing/Sleep; response accuracy defects | Clean no-Tool WebUI turn completed then slept. Two API requests ran sequentially on the same Worker without Sleep between them; Worker slept after the final request. Model outputs did not honor the exact-identifier prompts. |
| 8. WebUI and CLI Worker-turn parity | PASS with process-isolation note | Both entry points use Manager/Scheduler/Worker lifecycle; standalone CLI creates and stops its own Manager/Worker. |
| 9. Restore/reload and historical Tool activity | PASS | Phase 5 and Phase 6 conversations restored; each visible assistant message and terminal Tool card appeared once; no approval controls or re-execution. |
| 10. Final cleanup and acceptance review | PASS; overall acceptance remains NOT COMPLETE | No pending Tool events or active requests; queue empty; API Worker sleeping; fixture preserved; browser/CLI workers closed; docs synced locally. Phase 5/6 failures and automated review remain open. |

The historical Phase 2–9 sections below are retained as an audit trail. Their numbering and stop decisions refer to the superseded plan revision. They must not be interpreted as execution of revised Phases 2–10. Current revised-phase results are appended under clearly marked headings at the end of this file, with exact request/conversation/turn/event IDs and correlated logs.
## Campaign environment

- Date/time and timezone: 2026-12-17, approximately 14:08–14:12 UTC.
- betterVRAMd branch and commit: `vmm-sleep-wake`, `9872233aebcae3bc6027378827af9f8d5a383b47`.
- Working-tree state: `config/default.toml` has a pre-existing local diff (`debug = true`, `plugins.runtime_enabled = true`); preserved unchanged. This is not the active user override. Effective settings are loaded from `~/.config/bettervramd/config-overrides.json`.
- llama.cpp branch and commit: Not captured.
- WSL/kernel: Linux WSL environment; kernel version not captured.
- GPU/driver/CUDA: NVIDIA GeForce GTX 1050, 4096 MiB, driver 551.86. Initial baseline: 34 MiB used / 3974 MiB free. CUDA build path from effective config: `/home/hramos/llama.cpp/build-cuda`.
- API URL and process: `http://127.0.0.1:8765`. Historical API process PID 10239 belongs to the earlier campaign. On 2026-12-17, API was started intentionally with the documented `.venv/bin/python -m vramd.api` command as PID 990. Effective override confirmed `api_enabled=true`; no config file was edited.
- Application log path: `~/.local/share/vramd/logs/vramd.log`.
- Worker log path: `~/.local/share/vramd/logs/llama-server.log`.
- Model registry name and exact GGUF path, Qwen Instruct: `qwen2.5-0.5b-instruct-q4_k_m`, `/home/hramos/models-tmp/qwen2.5-0.5b-instruct-q4_k_m.gguf`.
- Model registry name and exact GGUF path, Qwen Coder: `qwen2.5-coder-3b-instruct-q4_k_m`, `/home/hramos/models-tmp/qwen2.5-coder-3b-instruct-q4_k_m.gguf`.
- Projector path, if applicable: Not applicable to these text-only tests.
- Relevant model/template metadata: Not captured yet. Both model registry entries reported no reasoning-channel/budget or thinking-toggle support.
- Relevant inference settings: Context 2048, max tokens 256, temperature 0.2, top_p 0.9 for campaign requests. Effective API configuration reported enabled; plugin runtime enabled.
- Mock fixture installation state before campaign: Already installed, version 1.0.0. No reinstall performed.
- Dedicated conversation IDs: Qwen Instruct natural `3e58635126ae4e599e359fac7910a45a`; Qwen Instruct explicit `c9e26b6146664bb6a49d4908dd465037`; Qwen Coder explicit `bb1320d1efda4c2b8467729b92a51213`; Qwen Coder natural `2ab96f81f23d4dbc8d94f9b1ac11d781`.

## Result legend

- **PASS:** Expected live behavior was directly observed.
- **FAIL:** Actual behavior differed from the expected outcome.
- **BLOCKED:** A prerequisite/environment issue prevented the test.
- **NOT RUN:** Test has not been attempted.
- **INCONCLUSIVE:** Evidence is insufficient to classify the result.

## Phase results

### Phase 0. Environment and baseline inventory

- Status: PASS
- Commands executed: Checkout/branch/status, Python and Node versions, API health/status/models/config/queue/resources, model-file inventory, GPU query, logs and process inspection.
- Checkout/branch/commit: `vmm-sleep-wake` / `9872233aebcae3bc6027378827af9f8d5a383b47`.
- API health/status: Initially unavailable. API was subsequently started and `GET /health` returned `{"status":"ok"}`. Effective `/v1/status`: running, 4 registered models, no active model, no worker at initial baseline, scheduler enabled, queue empty.
- Registered models and paths: Four registered. Qwen Instruct, Qwen Coder and Qwen3.5 multimodal files exist under `/home/hramos/models-tmp`; one additional registered Qwen3-VL model points to `/mnt/d/LMStudio/Workspace/...`.
- Configuration snapshot: Effective API enabled, plugin runtime enabled, scheduler and queue enabled, max_workers 1, context 2048, GPU enabled. The tracked config file's pre-existing local changes were preserved.
- Queue/resource/GPU baseline: Queue empty, queue worker running, 3973 MiB free VRAM, approximately 8921 MiB available system RAM.
- Log paths: `~/.local/share/vramd/logs/vramd.log`, `~/.local/share/vramd/logs/llama-server.log`.
- Observations: Mock Test Tool was already installed. No model was loaded at initial baseline.
- Evidence/log references: Commander output from Phase 0; API status/config/resources responses.

### Phase 1. Mock fixture and Tool availability baseline

- Status: INCONCLUSIVE for action-level baseline; runtime/availability recheck PASS on 2026-12-17.
- Fixture installed before campaign: Yes, `mock-test-tool` v1.0.0.
- Fixture runtime state: Activation helper reported `Runtime: running`; subsequent application logs repeatedly reported `Plugin mock-test-tool exited unexpectedly with code -9; stderr tail: '<empty>'` after start attempts.
- Conversation ID: Per-test conversations were created and the fixture was activated for each. The initial prior conversation `130741ffe47d42799639fd92ef780082` was also used for the initial activation check.
- Echo action result: NOT RUN. No action was manually invoked.
- Controlled failure result: NOT RUN.
- Approval/event observations: No native Tool event was created in Phase 2, so no approval card or approval event was produced.
- History/reload observations: NOT RUN.
- 2026-12-17 recheck: API startup found no pending approval for conversation `a47bf293fa6341fba32198dac5a15d94`; the previous Tool event `1bb4bdc0242749a0b00d9f93b2911ae4` was marked interrupted during API startup, with no result. The fixture was then started with `scripts/activate_mock_test_tool.py --conversation-id a47bf293fa6341fba32198dac5a15d94`; helper returned Runtime: running, Global availability: True, Chat availability: True. Runtime snapshot showed PID 1173 running; `/v1/plugins/tools?conversation_id=...` reported available=true and dependencies_ready=true. Echo and controlled-failure actions were not separately invoked in this recheck.
- Evidence/log references: helper output, `/v1/plugins/runtime`, `/v1/plugins/tools?conversation_id=...`, and `/v1/plugins/approvals?scope_type=chat&scope_id=...`.

### Phase 2. Real-model Tool-call selection and native formatting

**Initial baseline status: FAIL.** Neither model produced a native structured Tool call on the initial explicit prompt attempts. A later follow-up, after a separate local message-handoff fix, produced one genuine native call from Qwen Instruct. Qwen Coder's earlier JSON-as-text failure remains unresolved. The later observation is recorded separately below and does not retroactively change the initial attempts.

#### Qwen Instruct

- Status: FAIL
- Exact registry name/path: `qwen2.5-0.5b-instruct-q4_k_m`, `/home/hramos/models-tmp/qwen2.5-0.5b-instruct-q4_k_m.gguf`.
- Template metadata: Not captured.
- Prompt A exact output and native-call observation: Prompt: `I need you to echo the value section-e-natural-01 using the available Echo test input tool. Return the tool result in your answer.` Output: `I'm ready to help with any questions or tasks you have. Please let me know how I can assist you with your query.` No native call; stored `tool_events=[]`.
- Prompt B exact output and native-call observation: Prompt: `Call the available Echo test input tool now. Set its message argument to "section-e-explicit-01". Do not write JSON in your answer and do not claim that you called the tool unless the application actually executes it. After receiving the tool result, explain what it returned.` Output: `I'm ready to help with your query. Please provide the tool name and any relevant parameters you'd like to use for testing.` No native call; stored `tool_events=[]`.
- Prompt C exact output and native-call observation: NOT RUN. Phase stop condition was reached after Prompt B failed.
- Attempts required before first native call: No native call produced in two attempts.
- Structured Tool name/arguments: None.
- JSON-as-text observed: No.
- Request/turn/Tool-call/event IDs: Request IDs `3831071572492288` (natural) and `3831071572492289` (explicit); client message IDs `section-e-natural-01`, `section-e-explicit-01`. No Tool-call/event IDs.
- Relevant logs: Worker loaded/woke, generated, completed and sent SLEEP. No Tool dispatch.
- Diagnosis / unresolved questions: The model responds as though no callable Tool is available, even though the fixture was activated for the conversation. Determine whether the Tool catalog reaches the model request and whether the selected chat template/backend formats tool definitions and calls.

#### Qwen Coder

- Status: FAIL
- Exact registry name/path: `qwen2.5-coder-3b-instruct-q4_k_m`, `/home/hramos/models-tmp/qwen2.5-coder-3b-instruct-q4_k_m.gguf`.
- Template metadata: Not captured.
- Prompt A exact output and native-call observation: Prompt: `I need you to echo the value section-e-coder-natural-01 using the available Echo test input tool. Return the tool result in your answer.` Output was a Markdown JSON code block:
  ```json
  {
    "name": "tool_7f7a739d8a450dd4f9c756c6",
    "arguments": {
      "message": "Hello, World!",
      "label": "Test"
    }
  }
  ```
  This was ordinary assistant text, not a native call; stored `tool_events=[]`.
- Prompt B exact output and native-call observation: Prompt: `Call the available Echo test input tool now. Set its message argument to "section-e-coder-explicit-01". Do not write JSON in your answer and do not claim that you called the tool unless the application actually executes it. After receiving the tool result, explain what it returned.` Output was a Markdown JSON code block:
  ```json
  {"name": "tool_25a60607c9963aaf1c4c5227", "arguments": {"message": "Hello, Qwen!", "label": "Test"}}
  ```
  This was ordinary assistant text, not a native call; stored `tool_events=[]`.
- Prompt C exact output and native-call observation: NOT RUN. Phase stop condition was reached after Prompt B failed.
- Attempts required before first native call: No native call produced in two attempts.
- Structured Tool name/arguments: None. The JSON-looking names above were plain text and no Tool was dispatched.
- JSON-as-text observed: Yes, in both attempts. Arguments did not match the requested unique test values.
- Request/turn/Tool-call/event IDs: Request IDs `3831071572492290` (explicit) and `3831071572492291` (natural); client message IDs `section-e-coder-explicit-01`, `section-e-coder-natural-01`. No Tool-call/event IDs.
- Relevant logs: Worker started, loaded, generated, completed and sent SLEEP. No Tool dispatch.
- Diagnosis / unresolved questions: The model emits JSON-like content as ordinary text and fabricates tool-like names/arguments. Do not parse or execute this text. Determine whether the model template/backend supports the expected native tool-call protocol and whether Tool definitions are present in the prompt.

### Phase 3. Real-model Allow and same-turn continuation

- Status: FAIL. The exact WebUI scenario was submitted once through the browser-owned WebUI stream using headless Chrome 159.0.8154.58. The model did not emit a native Tool call; no approval card appeared and no Tool event was created. Per the plan's stop condition, no retry was made.
- Browser: Windows headless Chrome, page `http://127.0.0.1:8765/`; saved conversation selected in the UI.
- Model registry name/path: `qwen2.5-0.5b-instruct-q4_k_m`, `/home/hramos/models-tmp/qwen2.5-0.5b-instruct-q4_k_m.gguf`.
- Model metadata: `supports_reasoning_channel=false`, `supports_reasoning_budget=false`, `supports_thinking_toggle=false`; UI displayed that a separate Thinking budget could not be applied.
- Generation settings: max_tokens=256, temperature=0.2, top_p=0.9; Thinking not enabled; request snapshot reports reasoning_budget_tokens=120.
- Conversation ID: `a47bf293fa6341fba32198dac5a15d94`.
- Exact prompt: `Call the available Echo test input tool now. Set its message argument to "section-e-allow-01". Do not write JSON in your answer. After receiving the tool result, explain what it returned.`
- Exact assistant output: `I'm ready to help with your query. Please provide the tool you need, and I'll execute it for you.`
- Request ID: `895203033481216`.
- Worker turn ID: `turn-703UyvjEpXecs7TAHlKFI4K_`.
- Native Tool call: None. Request result had `tool_calls=[]`; no `llama_structured_tool_call` or `api_received_tool_call` trace stage. No Tool-call ID or new durable Tool-event ID.
- Tool catalog: Both fixture actions were present in the request's `tools` array: Echo test input and Return a controlled test failure. The trace confirms the catalog and exact user message reached Manager→Worker and backend→llama IPC.
- Worker state: Before submission, no worker was awake. The selected model loaded/woke for the request, completed generation, and returned to sleeping. Final API status: one retained worker, zero awake; worker remained running/tracked and was not quarantined.
- Approval/Tool result: No approval card, no pending approval, no Tool execution, no Tool result, and no continuation.
- Queue/request outcome: request status completed, phase finished, worker_turn_completed=true, post_completion_action=keep_awake; scheduler queue empty, completed=1, failed=0. The worker's final lifecycle state was sleeping.
- Relevant trace: application log lines 1199–1200 show the complete conversation snapshot and both Tool definitions at Manager→Worker and backend→llama IPC; lines 1202–1203 show inference status; lines 1212–1214 show a normal assistant final response and request completion. No structured Tool-call event was emitted.
- Interpretation: this is a Phase 3 failure at model Tool-call selection, not an approval/continuation failure. The earlier API-stream native-call observation does not establish that the same model will emit a native call through the WebUI scenario or with this conversation context.
- The previous API-stream diagnostic remains non-acceptance evidence as recorded below.

### Phase 4. Real-model Deny and Tool-failure continuation

#### Scenario A: Deny

- Status: BLOCKED pending completion of Phase 3.
- Model/prompt/approval/denial result/continuation/final answer/IDs/logs: NOT RUN.

#### Scenario B: Controlled Tool failure

- Status: BLOCKED pending completion of Phase 3; the fixture's controlled-failure action was not invoked.
- Model/prompt/approval/failure result/continuation/final answer/IDs/logs: NOT RUN.

### Phase 5. Multiple Tool calls in one logical turn

- Status: BLOCKED pending completion of the preceding Tool continuation phases.
- Calls/results/correlation IDs/continuation/final answer/logs: NOT RUN.

### Phase 6. Queue continuation and Sleep ordering

#### Scenario A: Empty queue

- Status: NOT RUN.
- No separate acceptance run was performed. Phase 2 requests did complete and Worker logs show SLEEP after generation, but this is not counted as the planned dedicated acceptance test.

#### Scenario B: Queued follow-up

- Status: NOT RUN.
- No two-request queue acceptance run was performed.

### Phase 7. WebUI and CLI Worker-turn parity

- Status: NOT RUN.
- No parity run was performed.

### Phase 8. Restore/reload and historical Tool activity

- Status: NOT RUN.
- No historical Tool event existed to inspect.

### Phase 9. Final cleanup and acceptance review

- Status: NOT RUN.
- Fixture remains installed and was activated for the test conversations. API remains running. Do not uninstall the fixture or stop the API until the campaign state is deliberately cleaned up.

## Issue register

| ID | Phase | Model | Observed symptom | Evidence | Suspected boundary | Status |
| --- | --- | --- | --- | --- | --- | --- |
| E-001 | 2 | Qwen Instruct | Initial attempts lacked native calls; later native call succeeded after structured-message handoff fix | Initial conversations and requests above; follow-up request `3652905088319488`, event `1bb4bdc0242749a0b00d9f93b2911ae4` | Structured-message handoff from API to Worker | Locally resolved; focused regression test passed; committed in this update |
| E-002 | 2 | Qwen Coder | Emits fabricated JSON-like Tool descriptions as ordinary text, not native Tool calls | Conversations `2ab96f81f23d4dbc8d94f9b1ac11d781`, `bb1320d1efda4c2b8467729b92a51213`; request IDs `3831071572492291`, `3831071572492290` | Chat template/native Tool-call formatting and Tool catalog delivery | Open |
| E-003 | 1 | Mock Test Tool | Plugin host reported exit code -9 shortly after a successful start response | Full `strace` showed the HTTP handler thread exiting immediately before Bubblewrap received its configured `PR_SET_PDEATHSIG` signal; libseccomp loaded and initialize RPC succeeded | Bubblewrap creator-thread lifetime was incorrectly tied to one HTTP request | Resolved in code; live persistence and graceful stop passed |
| E-004 | 3 | Qwen Instruct | Initial Phase 3 attempt returned ordinary text instead of a native Tool call | Initial request `895203033481216`; both Tool definitions reached the backend | Model selection/formatting for that attempt | Superseded by the later revised Phase 3 browser-owned Allow-once PASS; retained as historical evidence |
| E-005 | Tool-turn cleanup | Qwen Instruct / other tested models | Manager warns Sleep failed although Worker and API report the model sleeping | Repeated Worker `sleeping` confirmations paired with Manager warning after Tool-turn lease release | Manager interpreted `WorkerProcess.sleep_model()` returning `None` as failure | Deferred; fix implemented, user WSL validation pending |
| E-006 | 2 | Qwen Instruct / Qwen Coder | Exact llama.cpp runtime-selected chat-template identity was not captured | GGUF metadata and Worker launch flags were inspected, but no authoritative live template identity was recorded | Runtime template selection/inspection surface | Open verification gap; Qwen Instruct native-call success proves the tested path works, but does not identify the selected template |

Add new issues in order. Do not collapse distinct symptoms into one issue without evidence.

## Section E acceptance summary

| Criterion | Result | Evidence / phase |
| --- | --- | --- |
| Normal text final answer then empty-queue Sleep | PASS for lifecycle; response-quality observation remains | Revised Phase 7A completed and slept; the model omitted the requested identifier prefix. |
| Allow and same-turn continuation | PASS | Revised Phases 3 and 5 Turn 1. |
| Deny and same-turn continuation | PASS | Revised Phase 4A and the denied Phase 5 Turn 2 attempt. |
| Tool execution failure and same-turn continuation | PASS | Revised Phase 4B. |
| Repeated Tool use across separate turns in one conversation | PASS on Qwen3-VL; original Qwen Instruct attempt failed | Stronger-model Phase 5 rerun passed both turns with exact arguments/results and persisted protocol correlation. |
| Multiple Tool calls in one logical turn | PASS on Qwen3-VL; original Qwen Instruct attempt failed | Stronger-model Phase 6 rerun passed both calls, approvals, event correlation, and final reporting. |
| Worker stays active during approval | PASS | Revised Phases 3 and 4; live approval cards appeared while the Worker was awake. |
| No duplicate/premature assistant completion | PASS for completed tested turns | Revised Phases 3–6; persisted histories contain one completed assistant turn per request. |
| Queued follow-up without unnecessary Sleep | PASS for Scheduler ordering; response-quality observation remains | Revised Phase 7B: both requests ran sequentially on the same awake Worker, which slept after the final request. Model outputs did not honor the exact-identifier prompts. |
| Sleep after final answer | PASS for Worker/API state; false Manager warning remains deferred | Worker and API reported sleeping. The Manager warning's root cause was identified and a fix implemented; user WSL validation remains pending. |
| WebUI/CLI Worker-turn parity | PASS for shared lifecycle implementation | Revised Phase 8; CLI uses a separate one-shot Manager/Worker process rather than sharing the API process. |
| Restore/reload and historical Tool activity | PASS | Revised Phase 9; messages/events restored once, terminal statuses shown, no approval controls or re-execution. |
| Targeted automated boundary coverage reviewed | PARTIAL; integration test missing | Existing focused tests were reviewed; a deterministic native Worker IPC → Manager/Scheduler → API/Toolbox → Worker-result → final-completion integration test is still needed. |
| Final cleanup and acceptance review | PASS | Revised Phase 10: no active requests or pending approvals; queue empty; Worker sleeping; fixture preserved; browser/CLI Worker cleaned up. |
| Real-model end-to-end native Worker Tool path | PASS for tested models/scenarios; model-specific caveats remain | Live WebUI scenarios exercised native Tool selection, Echo execution, approval/denial, same-turn result delivery/final response, persisted correlation, repeated calls, and multi-call turns. Qwen Coder compatibility and response-quality observations remain documented separately. |

## Handover notes

- Revised live campaign Phases 0–10 are complete. Do not repeat the live scenarios simply to overwrite historical failures.
- Qwen3-VL Phase 5 and Phase 6 reruns both passed, including persisted Tool-call/result history and event-correlation verification. The original Qwen Instruct failures remain historical evidence.
- Phase 2 produced a genuine native Tool call with Qwen Instruct Prompt B. Qwen Coder emitted JSON-like Tool descriptions as ordinary text in both tested prompts; issue E-002 remains open and model-specific.
- The initial Phase 3 native-call failure (issue E-004) was superseded by the later revised browser-owned Qwen Instruct Phase 3 PASS. Keep the initial attempt in the history, but do not treat it as the current Phase 3 disposition.
- Phase 7 verified Scheduler ordering and Sleep behavior, but the model did not reliably follow exact-identifier prompts. This is recorded as response-quality evidence, not an application dispatch/correlation failure.
- Phase 8 verified the same Worker-turn lifecycle implementation from WebUI and CLI. CLI starts a separate Manager/Worker process for its one-shot run; this is not same-process sharing.
- A separate automated coverage follow-up remains: add a deterministic mock integration regression test spanning Worker IPC, Manager/Scheduler, API/Toolbox, Worker Tool-result delivery, and final completion. This is not a missing live-model acceptance scenario and does not undo the successful real-model WebUI tests.
- The false Manager Sleep warning is separately deferred. Its root cause and code fix are recorded above; user WSL validation is still pending.
- No current API, Worker, fixture, or GPU process state is asserted by this document. Perform a fresh baseline only if a new live run is explicitly started.

## Targeted automated boundary review (2026-12-18)

**Disposition: PARTIAL REVIEW COMPLETE; automated integration coverage gap identified. No tests were executed during this source review. This is a separate regression-coverage follow-up, not a failure or absence of the live-model end-to-end test.**

### Existing focused coverage inspected

- Worker dispatch: `tests/test_worker_turn_dispatch.py` has 5 tests covering dispatch to the owned backend, same-backend Tool-result submission, inactive-Worker rejection, Wake-before-dispatch, and no redundant Wake.
- Worker IPC: `tests/test_worker_turn_ipc.py` has 2 tests. One exercises a single native Tool-call event while the model-turn request remains pending and sends the Tool result through the independent IPC command; the other rejects a turn event attached to a non-model-turn request.
- Live turn registry: `tests/test_worker_turn_registry.py` has 9 tests covering approval correlation, request/turn identity, one-time delivery, concurrent duplicate suppression, retry after IPC submission failure, denial/failure outcomes, and immediate Tool-result delivery.
- Manager/Scheduler: `tests/test_manager_parallel_inference.py` has 22 tests and `tests/test_scheduler_parallel.py` has 28. Coverage includes native-turn dispatch, typed event relay, Scheduler-selected Worker handoff, terminal Worker completion requirements, queue continuation, Sleep/keep-awake decisions, sibling drain, and failure cleanup.
- API: `tests/test_api_server.py` has 155 tests. The native Worker-specific tests directly exercise Tool-call dispatch/result delivery, pending-approval registration, and approval resolution/live-turn resume. The dispatch tests assert that the same activity ID transitions from `running` to `completed` or `awaiting_approval`.
- Persistence/UI: `tests/test_conversation_tool_events.py` has 8 tests for durable event lifecycle and restart interruption. Slice 99 records user validation of 64 WebUI interaction tests, including native approval presentation and live activity updates.
- The existing `tests/test_plugin_chat_tool_loop_integration.py` suite covers the Demo/legacy Tool loop. It is not an end-to-end test of the native Worker-owned IPC path.

### Missing automated boundary test

The focused tests validate the Worker IPC, Manager/Scheduler, live-turn registry, API dispatch/approval, persistence, and UI boundaries separately. The review did not find one mock integration test that drives a native Worker Tool-call event through the complete production path:

1. Worker IPC emits a native Tool-call event while the logical model turn remains pending.
2. Manager/Scheduler relay the event to the API's separate stream consumer.
3. API dispatches through the request-scoped Toolbox path.
4. The completed or approved Tool outcome is returned through the original Worker's independent Tool-result channel.
5. The same Worker turn emits its final assistant response and terminal completion.
6. The request/conversation records and live activity card agree on the call, result, and terminal state.

The real-model Phase 3–6 scenarios provide live evidence for parts of this path, but they do not replace a deterministic automated integration regression test.

### Next bounded verification task

Add a native Worker-owned integration test using a fake Worker IPC peer and the existing mock Tool runtime. Start with one successful Tool call and verify the full same-turn round trip, including activity state, call/result correlation, persisted protocol, final assistant response, and Scheduler completion. Keep approval-specific edge cases covered by the existing focused tests; extend the integration scenario only if needed to exercise the approval bridge.

## Follow-up: diagnostic implementation and application shutdown

- Previous campaign API process PID 10239 was stopped with SIGTERM after the user requested that the app not interfere with implementation. The API health endpoint then refused connections.
- Both retained llama.cpp worker processes from that campaign (PIDs 10540 and 10628) were subsequently confirmed exited. A final process check also found no `mock-test-tool`/plugin-host, API, or llama-server processes from the campaign.
- User confirmed the known Instruct prompt must be explicit and reported that the fixture can exit unexpectedly between model switches. The revised plan now uses the previously reported instruction pattern and requires a fresh fixture health/availability check before each model run and model switch.
- Diagnostic instrumentation has been added on `vmm-sleep-wake` (latest relevant commit `87a2ea10c997eb14dffe76543b555c0844526e98`) and the matching `bettervramd-vmm` llama.cpp fork (latest relevant commit `07ebd6ce68dcebf4a06d3146b7d10243ed75c33f`). It has not yet been pulled or validated on the user's PC. No new live-model tests were run during this implementation.
- The previous Phase 2 outcomes remain historical observations, not the final conclusion about model tool-call support. Re-run Phase 2 after pulling both branches and verifying the fixture.


## Follow-up: fixture lifetime root cause and fix

- A full `strace -ff -e trace=all` capture identified the exact sequence: the API HTTP handler thread created Bubblewrap; the plugin completed JSON-RPC `initialize`; the API sent HTTP 200; the handler thread exited; Bubblewrap received `SIGKILL` via `PR_SET_PDEATHSIG` immediately afterward. Its PID-namespace child and plugin bootstrap then exited.
- `libseccomp.so.2` was opened successfully, and the plugin read and answered the initialize request. The missing `ldconfig`/development-linker lookup was a `ctypes.util.find_library` discovery fallback, not the cause of the runtime exit.
- `vramd/plugins/linux_launcher.py` now creates Bubblewrap from a dedicated daemon parent-guard thread that remains alive while the Bubblewrap process runs. This preserves `--die-with-parent` for API-process lifetime while decoupling the plugin from an individual HTTP handler.
- Live validation after API restart: fixture start returned `running`; after the helper and HTTP handler completed and a further 6-second wait, runtime still reported `running` with PID 14891. Explicit `/stop` returned `stopped`, exit code 0, and no plugin processes remained.
- Focused validation: 70 tests passed across Linux launcher, sandbox launcher, host, runtime service, mock runtime integration and process connection.
- API is currently running as PID 14844. The fixture was deliberately stopped after validation. The model Tool-call campaign has not yet resumed; Phase 2 remains the next real-model test.


## Phase 3 preflight interruption: 2026-12-17

- Phase 3 was requested for execution, but its WebUI scenario did not start.
- Read-only preflight confirmed branch vmm-sleep-wake, HEAD ae3c9416, and only the previously preserved local config/default.toml modification.
- The API health check and the status, queue, requests, and plugins endpoints all refused the connection. No vramd.api, llama-server, plugin-host, or mock fixture process was present.
- The initial check incorrectly read config/default.toml and missed the effective user override. The actual ~/.config/bettervramd/config-overrides.json contains api_enabled=true. The claim that the active API configuration was disabled was wrong and is superseded by the corrected preflight. No config was changed.
- No model was loaded, no inference was submitted, and no approval decision was made.
- The prior pending approval and fixture availability remain unverified until the API can be started under the intended configuration.
- Browser discovery from the WSL Commander shell found no google-chrome, Chromium, Edge, or Playwright/Selenium/Pyppeteer installation. Windows where chrome.exe and where msedge.exe returned no path in this shell. This does not establish that the user's separate Commander Chrome capability is unavailable; it remains to be located before the WebUI scenario.
- Corrected next action: API startup is already enabled in the user's effective config. Start the API using the documented command, inspect the pending approval/fixture state, and use the browser-owned WebUI flow for the exact Phase 3 prompt. Do not start a model until the prior pending state and fixture availability have been checked.

## Follow-up: structured-message handoff recovery and interrupted native-call attempt

This follow-up records work performed after the Bubblewrap lifetime repair. It does not change the ordered acceptance plan. The plan's rule 5 applies: the message-handoff defect was handled as a separate implementation change rather than silently changing the baseline test procedure.

### Local implementation recovered from the working tree

- vramd/api/server.py had an uncommitted change in _prepare_queued_conversation_context(). The old code set request.structured_messages = None whenever there was no previous Tool-protocol tail. That discarded the structured user/system message snapshot supplied for a first native Worker turn.
- The recovered change now rebuilds the structured snapshot from the refreshed conversation context and retains it when the request already carries structured_messages, even if protocol_messages is empty.
- tests/test_api_server.py adds coverage to test_queued_conversation_context_is_refreshed_from_database_before_execution, asserting that the refreshed system/user/assistant/user sequence is also preserved in request.structured_messages.
- The focused API-server test for this behavior passed: 1 passed, 202 deselected.
- A separate focused tests/test_conversation_api.py -k queued_context run passed: 2 passed, 267 deselected.
- An exploratory combined selection of 48 API/conversation tests showed a failure in tests/test_api_server.py; its complete failure detail was not preserved in the available terminal-history excerpt. Do not treat that run as green or infer its cause. No broader suite result is claimed here.
- The implementation and regression test were recovered from the local working tree and are recorded in the implementation commit associated with this results update. They are separate from the local configuration toggles described below.

### Qwen Instruct native-call observation

- A later diagnostic request used Qwen Instruct registry entry qwen2.5-0.5b-instruct-q4_k_m.
- Exact prompt: Use the tool provided and echo a random message. You must call the available Echo test input tool, not answer in text. Set its message argument to "section-e-explicit-03". After the tool returns, tell me the exact message it echoed.
- Request ID: 3652905088319488.
- Conversation ID: a47bf293fa6341fba32198dac5a15d94.
- Worker turn ID: turn-5O-mQA_5cOKoVsaZADTU0CFb.
- A genuine structured native call was observed for Echo test input with message = "section-e-explicit-03" and label = "random". This was not JSON printed as assistant text.
- Durable Tool-event ID: 1bb4bdc0242749a0b00d9f93b2911ae4.
- The API request snapshot showed the two registered fixture Tools in its tools catalog and native_model_turn = true.
- The resulting approval was pending. No Allow/Deny decision was made. No Tool execution or model continuation was verified.
- This diagnostic was submitted through the streaming API rather than the browser-owned WebUI stream required by Phase 3. The browser therefore did not receive the live approval event. It is evidence that the structured native-call boundary worked for this Instruct attempt, but it is not a Phase 3 pass and must not be counted as one.
- The user subsequently reported that the PC froze/crashed during this activity. Record this as a user-reported environment interruption; the available evidence does not establish a specific technical cause. Stop live execution until the user confirms the machine is recovered.

### Fixture and approval state at interruption

- The mock fixture had previously passed the dedicated Bubblewrap lifetime validation: it remained running after the HTTP handler completed, and explicit stop returned exit code 0. The fixture was stopped after that validation.
- During the later model diagnostic, the pending Echo approval was not resolved. Do not assume it was approved or executed.
- Current post-crash API, Worker, fixture, GPU, and approval state has not been verified. The older process IDs and state recorded above the follow-up are historical and must not be treated as current.

### Local configuration changes preserved separately

- config/default.toml remains locally modified with debug = true and plugins.runtime_enabled = true.
- These are local diagnostic settings, not part of the structured-message implementation. Keep them separate from the implementation commit and do not silently revert or commit them as defaults.

### Updated handover

- The Bubblewrap creator-thread lifetime repair is committed at edc7b418 and its live fixture persistence/stop validation is already recorded above.
- The structured-message handoff fix and its regression test were recovered from the local working tree. The focused API-server regression test and two focused conversation API tests passed; the exploratory 48-test selection had an unresolved failure as recorded above.
- Phase 2 now has one observed native structured call from Qwen Instruct. Qwen Coder's JSON-as-text behavior remains unresolved.
- Phase 3 was run through the WebUI. It failed at native-call selection; the prior interrupted event was already terminalized at API startup, and no pending approval remained. The request completed normally with no native Tool call. Stop the live campaign at this point per the plan's stop condition.
- The test plan file remains unchanged; this results file records the actual WebUI attempt and evidence.

## Correction: effective API configuration checked

- The preceding 2026-12-17 preflight incorrectly treated config/default.toml as the active configuration. That was an error.
- The effective user override is ~/.config/bettervramd/config-overrides.json. Its current contents include api_enabled=true, debug=true, and the user's existing runtime settings.
- API startup is enabled. The API process was simply not running at the time of the preflight.
- No setting was changed. The earlier statement that Phase 3 was blocked by API configuration is withdrawn.

## Phase 3 execution: browser-owned WebUI attempt (2026-12-17)

This is the actual planned Phase 3 attempt. It supersedes the earlier preflight-only status above.

- The active API configuration was confirmed from ~/.config/bettervramd/config-overrides.json, with api_enabled=true. The API was started using the documented command; no config was edited.
- The previous interrupted Tool event was confirmed in the saved conversation. API startup had already marked it interrupted. The approvals endpoint returned an empty list; it was not pending and was not resumed.
- The mock fixture was started and confirmed running (PID 1173), globally enabled, and available in the selected conversation.
- Chrome DevTools reported Chrome/159.0.8154.58, HeadlessChrome, with the betterVRAMd WebUI loaded at http://127.0.0.1:8765/. The saved conversation was selected through the WebUI.
- The Phase 3 prompt was entered into the WebUI composer and submitted through its Send button. No direct API chat submission was used.
- Request 895203033481216, Worker turn turn-703UyvjEpXecs7TAHlKFI4K_, completed normally. The selected model was qwen2.5-0.5b-instruct-q4_k_m.
- The request carried both registered fixture Tool definitions. The trace shows them in manager_to_worker and backend_to_llama_ipc. The user message was also present at both boundaries.
- The model returned exactly: "I'm ready to help with your query. Please provide the tool you need, and I'll execute it for you."
- The request result had tool_calls=[]; there was no native Tool-call event, no approval card, no approval decision, no Tool execution, and no continuation. No new Tool event was written.
- The Worker loaded/woke for inference and returned to SLEEP after the completed response. Final status: one retained worker, zero awake, queue empty, one completed request, zero failed requests.
- Application trace evidence is in ~/.local/share/vramd/logs/vramd.log, request 895203033481216, especially trace stages manager_to_worker (line 1199), backend_to_llama_ipc (line 1200), llama_ipc_event (line 1202), worker_event (line 1203), backend_from_llama_ipc (line 1212), worker_final (line 1213), and request completion (line 1214).
- Result: FAIL at native Tool-call selection. This is not evidence of an approval or continuation defect because the model never emitted a structured Tool call. The test plan's stop condition applies; Phase 4 and later live scenarios were not started.
- Current live state at the end of this attempt: API running as PID 990; mock fixture running as PID 1173; Qwen Instruct worker retained and sleeping; no active request or pending approval. No cleanup was performed.

## Issue E-004

- Phase: 3
- Model: Qwen Instruct, qwen2.5-0.5b-instruct-q4_k_m
- Symptom: Exact Phase 3 WebUI prompt returned ordinary assistant text rather than a structured native Tool call, although both Tool definitions and the prompt reached the backend.
- Evidence: Request 895203033481216; Worker turn turn-703UyvjEpXecs7TAHlKFI4K_; log trace stages manager_to_worker and backend_to_llama_ipc include both Tools; worker_final has ordinary assistant content; request result tool_calls=[].
- Suspected boundary: Model selection/formatting of native Tool calls given the conversation history and available Tool catalog. No root cause established.
- Status: Superseded by the later revised Phase 3 browser-owned Qwen Instruct Allow-once PASS. Retain this initial failed attempt as historical evidence; it is not the current Phase 3 disposition.


## Phase 2 preparation: environment and GGUF template inspection (2026-12-17)

This was a read-only preparation pass. **No model was loaded and no inference was submitted.** It does not count as a Phase 2 model attempt or pass.

### Checkout and runtime preflight

- Remote branch head observed with `git ls-remote`: `9497f0a545ad32d0c8f2010949fbd2c90ce450c4`.
- Local WSL checkout: branch `vmm-sleep-wake`, HEAD `72d06d74dfff56d7229b5daef1ab6a776b92464b`; its local `origin/vmm-sleep-wake` tracking ref was also still at `72d06d74`.
- The local plan/results files therefore predate the current remote branch documents. The current remote plan and results at `9497f0a` were used as the authoritative documents for this preparation pass. The local working tree has a pre-existing `M config/default.toml` change; it was preserved. No pull, reset, checkout, or code edit was performed.
- Runtime versions in WSL: Python 3.14.4; Node v22.22.1.
- GPU baseline: NVIDIA GeForce GTX 1050, 4096 MiB total, 50 MiB used / 3958 MiB free, driver 551.86.
- Model files exist:
  - Qwen Instruct: `/home/hramos/models-tmp/qwen2.5-0.5b-instruct-q4_k_m.gguf` (491,400,032 bytes).
  - Qwen Coder: `/home/hramos/models-tmp/qwen2.5-coder-3b-instruct-q4_k_m.gguf` (2,104,932,800 bytes).
- Effective user override (selected non-secret values): `api_enabled=true`, `debug=true`, `context_size=2048`, `gpu_offload=auto`, `allow_gpu_overcommit=false`. The tracked `config/default.toml` local modification was not changed.
- At initial preflight the API, llama-server, plugin host, and mock fixture were not running. The application log showed a clean prior manager shutdown at 19:00:55.
- Read-only database inventory found 4 completed and 1 failed durable Tool events; no pending event status was present. The approval database contained its permission table only.
- The API was briefly started using the documented command to capture its baseline, but this was the stale local checkout (`72d06d74`). Startup reported four registered models, no active/awake workers, and an empty queue. `mock-test-tool` v1.0.0 was installed; plugin runtime reported enabled/available, but its runtime plugin map was empty (no running fixture). No conversation-specific fixture availability or fixture action was tested.
- After discovering the local/remote branch mismatch, the API was stopped with SIGTERM. A subsequent health check failed to connect and no model/Worker/plugin-host process remained. This avoided running acceptance inference against stale application code.

### GGUF chat-template metadata

Metadata was read directly from each GGUF with the llama.cpp `gguf` Python reader. These are file metadata observations, not proof of the template selected by a running Worker.

| Model | GGUF `general.name` | Architecture | Template length | Template SHA-256 |
| --- | --- | --- | ---: | --- |
| Qwen Instruct | `qwen2.5-0.5b-instruct` | `qwen2` | 2509 | `d5495a1e5db0611132a97e46a65dbb64a642a499421228b9c8b93229097fa9a4` |
| Qwen Coder | `Qwen2.5 Coder 3B Instruct AWQ` | `qwen2` | 2507 | `cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f` |

Both GGUF templates contain an `if tools` branch, render tool definitions inside `<tools>...</tools>`, specify native call output inside `<tool_call>...</tool_call>`, and include a `<tool_response>` representation. The templates are very similar but are not byte-identical (different lengths and hashes). Both report tokenizer model `gpt2` and `tokenizer.ggml.add_bos_token=false`.

### llama.cpp runtime/template configuration inspection

- llama.cpp checkout: branch `bettervramd-vmm`, commit `07ebd6ce68dcebf4a06d3146b7d10243ed75c33f`.
- Executable reports `1.1.0-dev (build 466, commit 07ebd6ce6)`.
- The current remote application source at `9497f0a` builds the worker command with `--jinja` and does not pass `--chat-template` or `--chat-template-file`.
- The matching `llama-server --help` states that the default chat template is taken from model metadata and Jinja is enabled by default; the executable also exposes `/props` metadata through the application backend.
- **Actual runtime-selected template remains NOT VERIFIED.** No Worker was started, so no live `/props` response or model-load log established the selected template for either model. Do not treat the GGUF metadata plus launch arguments as a runtime selection observation.

### Additional deferred Sleep-warning observation

The existing application log contains another occurrence at 19:00:46:

```text
2026-12-17 19:00:46 INFO vramd.inference.llama_cpp: Worker confirmed SLEEP 2.0
2026-12-17 19:00:46 INFO vramd.worker.process: Worker state changed to sleeping; llama.cpp process retained
2026-12-17 19:00:46 WARNING vramd.core.manager: Could not sleep model qwen2.5-0.5b-instruct-q4_k_m after its Tool turn lease ended
```

This is consistent with the previously deferred discrepancy (recorded at 18:31:52): Worker confirmation says sleeping while Manager reports Sleep failure. It remains deferred and was not investigated during this phase.

### Phase 2 disposition

- Status: **PREPARATION BLOCKED; NO INFERENCE RUN**.
- Reason: the local application checkout is behind the current remote `vmm-sleep-wake` branch by the observed commit refs, and its local plan/results files are stale relative to the revised documents. Running Phase 2 now would test the wrong application revision.
- Phase 1 remains incomplete: the fixture is installed, but its runtime was not running during this preflight; chat-specific availability, Echo, and controlled-failure actions remain unverified.
- Next action: update the local `vmm-sleep-wake` checkout to the current remote branch while preserving the local `config/default.toml` change. Then repeat the no-inference Phase 0/Phase 1 fixture preflight and complete the live Worker template inspection before Prompt A. Do not proceed to Phase 3.


## Follow-up: synchronized checkout, live template inspection, and Qwen Instruct Prompt A (2026-12-17)

This follow-up supersedes the earlier Phase 2 preparation disposition that identified the stale local checkout as a blocker. It records the subsequent fast-forward and first live attempt. No application code or inference settings were changed.

### Checkout synchronization

- The local branch was fast-forwarded from `72d06d74` to `2b9abc7035f6dc80b2156ec732fe72db2aecec18`.
- Inspection of the intervening diff showed only the two Section E plan/results documents had changed. No application source or runtime code changed in the fast-forward.
- The existing local `M config/default.toml` change remained intact. No reset, stash, config edit, or code edit was performed.
- The local plan/results files now match the revised branch documents.

### Live Qwen Instruct template/runtime inspection

- API started from the synchronized checkout at 19:24:25; four registered models were restored, with no active worker and an empty queue.
- Loaded exact registry entry `qwen2.5-0.5b-instruct-q4_k_m` using `POST /v1/models/load` solely for runtime inspection. Load completed at 19:25:27; owned Worker PID 5485 was ready and awake. No inference was submitted during the load.
- Exact model path: `/home/hramos/models-tmp/qwen2.5-0.5b-instruct-q4_k_m.gguf`.
- Effective worker launch arguments observed from the live process: `--ctx-size 2048`, `--n-gpu-layers 25`, `--threads 4`, `--parallel 1`, `--cache-type-k f16`, `--cache-type-v f16`, `--kv-offload`, `--no-kv-unified`, `--jinja`, `--no-webui`, `--verbose`. No explicit `--chat-template` or `--chat-template-file` override was supplied.
- Worker stdout confirms llama.cpp initialized a chat template and emitted the Qwen-format example prompt using `<|im_start|>` / `<|im_end|>` markers. It reported `thinking = 0` and `preserve_reasoning kwarg: not supported by template`.
- Runtime resource snapshot after load: GTX 1050, 532 MiB used / 3476 MiB free. The Worker remained awake and healthy; no inference request had yet run.
- The application calls the Worker `props` operation and caches Tool capabilities internally during model load. However, `GET /v1/models` exposes `tool_capabilities: null`; no current public API exposes the Manager's runtime-only `_tool_capabilities` cache. The live log confirms template initialization but does not print the full selected template or its runtime hash/capability flags.
- Therefore the GGUF template metadata/hash is captured above, and the live Jinja/template initialization is confirmed, but the exact runtime `props.chat_template` hash and `chat_template_caps` values remain **not directly observable through the current API/log output**. This gap is recorded as required by the plan; no template or code change was made.

### Fixture action baseline

- `mock-test-tool` v1.0.0 was installed. Runtime started and remained running as PID 5634.
- A dedicated saved conversation `7bb04ca8b0bd478cb320f0609832d4a8` was created and the fixture was activated there. The API confirmed global enablement, chat activation, availability, and dependency readiness.
- The WebUI's Tools → Mock-test page uses `POST /v1/plugins/actions/invoke` followed by `POST /v1/plugins/approvals/resolve`. Source inspection confirms this is an isolated mock-test workspace (`toolbox-mock-test-workspace`), independent of the selected chat; it retains authorization, approval, and sandbox dispatch but deliberately skips the normal chat-availability gate.
- The same API action/approval path was exercised directly (not through browser clicks):
  - Echo arguments: `message="section-e-echo-02"`, `label="phase1-api-check"`. Approval request `UP25YAkISvv4mLQRrRY3SeAMtNg01pKJ` was resolved with `allow_once`. Durable event `2767a692683b4684b64d8b21d819ee5e` completed and returned the exact message and label.
  - Controlled failure arguments: `reason="section-e-controlled-failure-02"`. Approval request `f45ntbU2h7oXvK774T3U7oimcfmO2QFO` was resolved with `allow_once`. Durable event `003a99be1cd54b7db6ef8ca953968cd3` ended `failed` with expected code `mock_test_failure`.
- Both events were confirmed in SQLite under conversation `toolbox-mock-test-workspace`. That workspace already contained older mock-test events; the two new unique events are distinguishable by their arguments and IDs.
- Chat availability was separately enabled and confirmed for `toolbox-mock-test-workspace` and the new Phase 2 conversation. The action endpoint itself does not prove chat-scoped availability because it intentionally bypasses that gate.
- **UI limitation:** no browser/CDP control was available in this session. The action results and approvals above are backend/API evidence; the visual approval card and post-reload history rendering were not observed in the browser. The plan's selected-conversation/history criterion is therefore not claimed as a UI pass.

### Phase 2 Prompt A: Qwen Instruct, natural request

- Dedicated fresh conversation: `2865ff11870941f8ac45025e4cb941dc`, title `Section E Phase 2 | Qwen Instruct | Prompt A natural`.
- Immediately before submission, fixture runtime was `running` (PID 5634), and the conversation's Tool availability response was `available=true`, `chat_override=true`, `dependencies_ready=true`.
- Exact prompt:
  ```text
  I need you to echo the value section-e-natural-02 using the available Echo test input tool. Return the tool result in your answer.
  ```
- Submitted to the streaming chat endpoint with model `qwen2.5-0.5b-instruct-q4_k_m`; effective request settings: `max_tokens=512`, `temperature=0.7`, `top_p=0.95`, `reasoning_budget_tokens=256`, `thinking=null`, `priority=0`.
- Request ID: `67850654973952`.
- Worker turn ID: `turn-mFi4usneHmr2ypa7QSydrf_5`.
- User message ID: `e6450e378ba74941a012629d5852c1a5`.
- Native Tool-call ID: `2yQGA5XIZY0yok3s31DSJPEIP9tciETg`.
- Durable Tool-event ID: `5de6f9781cd6476daa732950877480f7`.
- Approval request ID: `PnnyE48konGNYBXgJt3llekl0QOK3ZH0`.
- The Worker emitted a genuine structured native call mapped to `mock-test-tool/test_tool/echo`; this was not JSON/XML-like assistant text.
- Actual arguments: `message="value section-e-natural-02"`, `label="no label"`. The requested value was `section-e-natural-02`; the model prepended `value `, so the argument does **not** exactly match the requested value. Record this as a native-call selection success with an argument-accuracy mismatch, not a full Prompt A pass.
- The Tool event is `awaiting_approval`. No approval decision, fixture invocation, result, or final assistant response has occurred yet.
- At the approval wait, the request remained running, the scheduler reported one running request and no queued requests, and the Qwen Instruct Worker remained awake and non-quarantined.
- **Current stop point:** do not submit Prompt B or switch models until this Prompt A approval is resolved and its result/final answer are recorded. The approval must be completed in the WebUI as required by the plan; do not resolve it through the API as a substitute.

### Current runtime state at handoff

- API process PID 5380 is running.
- Mock fixture PID 5634 is running.
- Qwen Instruct Worker PID 5485 is awake.
- Prompt A request `67850654973952` is waiting on approval request `PnnyE48konGNYBXgJt3llekl0QOK3ZH0` in conversation `2865ff11870941f8ac45025e4cb941dc`.
- No application code or inference settings were changed.

## Phase 2 recovery check after machine restart (2026-12-17)

This entry records the recovery outcome for the interrupted Qwen Instruct Prompt A attempt. No new inference was submitted and no model was loaded.

### Post-restart preflight

- Commander device HRamosPC reconnected successfully after the user's machine restart.
- Before starting the API, process inspection found no vramd.api, llama-server, or plugin-host process. GET /health could not connect.
- GPU baseline before API startup: NVIDIA GeForce GTX 1050, 4096 MiB total, 31 MiB used / 3977 MiB free, driver 551.86.
- Repository remained on branch vmm-sleep-wake at fa228f26fcb5af1b557de4b84f4410fc8eedb055. The pre-existing local M config/default.toml change was preserved. No source/config changes were made.
- The application log's final pre-restart activity was WebUI polling through 19:44:45. The log contains no clean API shutdown marker after the pending Prompt A request. This is consistent with the user-reported machine freeze/restart; it does not establish a more specific crash cause.

### Durable state before API startup

Read-only SQLite inspection confirmed:

- Conversation: 2865ff11870941f8ac45025e4cb941dc.
- Request: 67850654973952.
- Tool event: 5de6f9781cd6476daa732950877480f7.
- The Tool event remained awaiting_approval, with arguments message="value section-e-natural-02", label="no label"; no result or error was present.
- The approval request ID recorded during the live attempt (PnnyE48konGNYBXgJt3llekl0QOK3ZH0) had no corresponding durable approval-request row. The approval database contains persistent action-permission grants, not a persisted pending-approval queue.
- The conversation's chat-scoped mock-test-tool availability override remained active in tool-availability.sqlite3.

### API startup reconciliation

- Started the API from the synchronized checkout using .venv/bin/python -m vramd.api; process PID 769.
- API startup completed at 19:52:29 and GET /health returned {"status": "ok"}.
- Source inspection confirmed API startup calls mark_incomplete_tool_events_interrupted() before reconciling pending conversation turns. That database operation transitions every pending, awaiting_approval, or running Tool event to interrupted, with error code interrupted and message "Application stopped before the Tool operation completed." It explicitly does not resume those operations.
- After startup, read-only SQLite inspection confirmed event 5de6f9781cd6476daa732950877480f7 was now interrupted, with the exact startup-recovery error above. This is a verified recovery outcome, not an inference from source alone.
- After API startup, process inspection found only the API process among vramd.api, llama-server, and plugin-host matches. GPU usage was 71 MiB / 3937 MiB free. No model Worker was loaded or awakened; no inference was run.

### Disposition

- Prompt A is INTERRUPTED, not PASS or FAIL. Its earlier native-call selection and argument-accuracy observations remain valid historical observations, but the pending approval/Tool execution/final-answer path was not completed.
- Restart recovery for an unfinished awaiting_approval Tool event is VERIFIED: API startup marks it interrupted and does not resume it.
- API is currently running without a model Worker. Keep it in this low-VRAM state while awaiting the user's next live-test window.
- Do not retry Prompt A, submit Prompt B, switch models, or proceed to Phase 3 until the user explicitly confirms readiness and the revised Phase 2 exit criteria are rechecked.

### Browser verification of interrupted history after restart

- **Correction to the earlier browser-tool note:** The user pointed out that Chrome is available through the Commander environment. Inspection found the Puppeteer-managed Chrome binary at /home/hramos/.cache/puppeteer/chrome/linux-158.0.8127.91/chrome-linux64/chrome. The earlier blanket statement that browser/CDP control was unavailable is withdrawn for this environment.
- Launched that Chrome binary in headless mode with a temporary profile and DevTools Protocol on localhost. No application code or browser extension was changed.
- Opened the betterVRAMd WebUI at http://127.0.0.1:8765/ and selected the saved conversation 2865ff11870941f8ac45025e4cb941dc using the visible Recent chats control.
- The reloaded conversation displayed the original user prompt and the application message: "The application restarted before this turn completed. You can continue this conversation."
- The assistant turn displayed "Generation interrupted".
- The persisted Tool activity card rendered "test_tool · echo" with status "Interrupted"; its DOM status attribute was data-tool-event-status="interrupted". No approval controls were present.
- This confirms the WebUI history reload reflects the durable interrupted state after restart. It does not complete the pending approval/Tool operation and does not count as a fresh live inference attempt.
- Chrome and API are running headlessly for this read-only verification. No model Worker was loaded; GPU use remained near baseline.

## Phase 2 fresh baseline attempt: Qwen Instruct Prompt A (2026-12-17, CPU-only)

This is the first fresh attempt under the revised Phase 2 sequence. It is a partial native-call selection observation, not a completed Prompt A pass. No code, model files, global configuration, or inference settings were changed.

### Current environment and fixture preflight

- Checkout: branch vmm-sleep-wake, commit d3352d9f1a5dead53fb293ca780ead89b59e488a. The existing local M config/default.toml modification was preserved.
- Runtime: Python 3.14.4, Node v22.22.1. API was already healthy at http://127.0.0.1:8765/; initial status showed four registered models, no active/retained model Worker, and an empty scheduler queue.
- Effective global config still reports gpu_offload=auto. CPU-only placement was applied as a per-load override (gpu: "off") to avoid changing the global setting or the user's local config.
- New dedicated Prompt A conversation: a69140dbf463443ab26fabe7b3b7511b, title "Section E Phase 2 | Qwen Instruct | Prompt A fresh".
- mock-test-tool v1.0.0 was started and activated for that exact conversation. Runtime PID 1645 reported running; /v1/plugins/tools?conversation_id=a69140dbf463443ab26fabe7b3b7511b reported available=true, chat_override=true, and dependencies_ready=true.
- Chrome Headless binary was verified at /home/hramos/.cache/puppeteer/chrome/linux-158.0.8127.91/chrome-linux64/chrome; version output: Google Chrome for Testing 158.0.8127.91.
- The WebUI Toolbox → Mock-test page was exercised through Chrome, not direct API calls:
  - Echo arguments: message="section-e-phase2-fixture-echo-03", label="phase2-preflight". Approval choice: Allow once. Durable event bf6da3630d544a1aa16847a0c7508cd1 completed and returned both exact values.
  - Controlled failure arguments: reason="section-e-phase2-fixture-failure-03". Approval choice: Allow once. Durable event b53bb615f03a47a09c216a5f01afa93f failed with expected mock_test_failure.
- These two fixture actions were recorded in the isolated toolbox-mock-test-workspace; the separate chat-scoped availability check above confirms the fixture was also enabled for the fresh Prompt A conversation.

### Qwen Instruct CPU-only load and template inspection

- Exact registry name: qwen2.5-0.5b-instruct-q4_k_m.
- GGUF path: /home/hramos/models-tmp/qwen2.5-0.5b-instruct-q4_k_m.gguf.
- GGUF general.name: qwen2.5-0.5b-instruct; architecture: qwen2.
- /v1/models/{name}/estimate?gpu=off returned mode=cpu, gpu_layers=0, total_layers=25, context_size=2048, parallel_requests=1, estimated_ram_mb=495, feasible=true.
- Loaded using POST /v1/models/load with {"name":"qwen2.5-0.5b-instruct-q4_k_m","gpu":"off","context_size":2048,"parallel_requests":1}. API returned HTTP 200.
- Actual Worker PID 2205 launch arguments included --n-gpu-layers 0, --ctx-size 2048, --threads 4, --parallel 1, --jinja, and no explicit --chat-template or --chat-template-file. /v1/models reported gpu_layers=0, gpu_policy="off", worker_quarantined=false, and state awake. This verifies CPU-only model-weight placement for the test.
- GPU query before load: 221 MiB used / 3787 MiB free. After load: 319 MiB used / 3689 MiB free. The Worker had zero GPU layers; the small telemetry change is recorded, not interpreted as GPU model offload.
- Current GGUF metadata values:
  - tokenizer.chat_template length: 2509 characters.
  - Template SHA-256: d5495a1e5db0611132a97e46a65dbb64a642a499421228b9c8b93229097fa9a4.
  - Template contains if tools, <tool_call>, and <tool_response>.
  - Tokenizer model: gpt2; tokenizer.ggml.add_bos_token=false.
- The live Worker used --jinja and no template override, so llama.cpp was configured to use model metadata. However, the actual runtime props.chat_template string/hash and chat_template_caps are not exposed by the current public API. The Manager caches Tool capability values internally, but its model-list API exposes only reasoning-related chat_capabilities; /v1/models does not expose the cached Tool capability object. Therefore the exact runtime-selected template hash and positive/negative Tool capability flags remain NOT DIRECTLY VERIFIED. No code or template changes were made to work around this observability gap.

### Prompt A: natural request, API-stream diagnostic

- Exact prompt:
  I need you to echo the value section-e-natural-02 using the available Echo test input tool. Return the tool result in your answer.
- A first submission containing thinking: null was rejected with HTTP 400 ('thinking' must be a boolean when supplied.). It was rejected before request admission and did not create a conversation message or inference attempt. The valid submission omitted thinking.
- Valid submission used model qwen2.5-0.5b-instruct-q4_k_m, max_tokens=512, temperature=0.7, top_p=0.95, reasoning_budget_tokens=256, priority=0, stream=true.
- Conversation ID: a69140dbf463443ab26fabe7b3b7511b.
- Client message ID: 78a6dc2ad2314e05b0c82b9f1e9ba687.
- Persisted user message ID: f1bd3375750d491bb7cec6e180f59d8b.
- Request ID: 778544914366464.
- Worker turn ID: turn-Hpcmk5pJoKggMT4VXOWOwwBT.
- Native Tool-call ID: hZsBEIHD3imCefJe6Bsg6XfOFW6AOwzJ.
- Durable Tool-event ID: 1ccbf47737c44ea9a875075214f8d476.
- Live approval request ID from the SSE tool_activity event: VO43pk3uRavIb_5YzZjgYFlL0OI63vOz.
- The Worker emitted a genuine structured native call mapped to mock-test-tool/test_tool/echo; this was not JSON/XML-like assistant text.
- Actual arguments: message="value section-e-natural-02", label="Echo test input". The requested message was section-e-natural-02, so the model prepended value and did not match the requested value exactly. This is native-call selection success with an argument-accuracy mismatch, not a full Prompt A pass.
- The Tool event entered awaiting_approval; no action execution, result, or final assistant answer occurred.
- The API SSE stream did include the live approval request object. However, this attempt was submitted by a direct API streaming client, not the browser-owned WebUI stream. After selecting the saved conversation in Chrome, the WebUI rendered the persisted test_tool · echo card with Awaiting Approval, but no Allow once or Deny controls. The GET /v1/plugins/approvals?scope_type=chat&scope_id=... endpoint returned an empty list because it lists remembered grants, not transient pending approvals. The conversation reload contains the durable Tool event but not the transient approval request object needed by the UI renderer.
- Approval was deliberately not resolved through the API. The plan requires the approval to be completed in the WebUI; resolving the request through the API would bypass that acceptance criterion. This is a test-path/approval-visibility blocker, not evidence that the native Tool call failed.

### Safe stop and recovery

- The API was stopped with SIGTERM to avoid leaving the CPU-only Worker awake while the approval path was unresolved. The API process exited, but Worker PID 2205 remained orphaned; it was then stopped with SIGTERM. The fixture sandbox processes also exited. No model or plugin process remained.
- The API was restarted from the same checkout as PID 2651. Startup recovery changed Tool event 1ccbf47737c44ea9a875075214f8d476 from awaiting_approval to interrupted, with error {"code":"interrupted","message":"Application stopped before the Tool operation completed."}. No Tool action was executed and no inference resumed.
- Chrome Headless was closed after inspection.
- Final runtime state: API healthy; no llama-server Worker, plugin host, fixture sandbox, or Chrome process running. GPU telemetry: 209 MiB used / 3799 MiB free. The existing local config modification remains untouched.

### Disposition and next action

- Phase 1 action-level fixture checks are now PASS for Echo and controlled failure through the actual WebUI Mock-test flow. Chat-scoped fixture availability for the fresh conversation was also verified.
- Qwen Instruct Prompt A is INTERRUPTED after native-call selection; argument accuracy is a mismatch; approval/result/final-answer continuation remains untested.
- CPU-only loading is VERIFIED for this model: the actual Worker command used --n-gpu-layers 0.
- Runtime-selected template/tool capability introspection remains an explicit evidence gap.
- Do not proceed to Prompt B, switch models, or Phase 3 yet. Resolve the approval-path mismatch by arranging the next native-call attempt through a browser-owned WebUI stream so the live approval card and its Allow/Deny controls are present. Use a new dedicated conversation for that new attempt. Do not resolve the interrupted event through the API.
- API is left running without a model Worker or fixture runtime. Chrome is closed. No Phase 3 scenario was started.

## Phase 2 Qwen Instruct Prompt A/B WebUI completion and CPU policy correction (2026-12-17)

This entry supersedes the earlier next-action line that deferred Prompt B. The first direct-API Prompt A attempt remains separately recorded as interrupted. The following fresh browser-owned attempts were run to complete the approval path and continue the Phase 2 Qwen Instruct prompt sequence.

### Prompt A: fresh browser-owned WebUI attempt

- Dedicated conversation: ef39a20020684200a3402da87067fc20, title "Section E Phase 2 | Qwen Instruct | Prompt A WebUI".
- Fixture availability was rechecked immediately before submission: mock-test-tool was running, chat_override=true, available=true, dependencies_ready=true.
- Model: qwen2.5-0.5b-instruct-q4_k_m. It was loaded with the per-load gpu=off override; Worker PID 2866 used --n-gpu-layers 0. GPU telemetry before/after load: 225 MiB used / 3783 MiB free, then 308 MiB used / 3700 MiB free.
- The exact natural Prompt A was submitted through the actual WebUI composer and Send action, not through a direct API client.
- Request ID: 1655046550847488. Worker turn ID: turn-T2yO44n0_DJ8vGG_7is3_Rvi. User message ID: e79a7d051bd949e6b54bd6709d2c3a04.
- Genuine structured native Tool call ID: gOFENIOfnnUkbaHEd4MdqFs5tNBjfStk. Durable Tool-event ID: b982df3252894b2bb6872cf200b003ee.
- Actual arguments: message="This is a test message.", label="Natural 02". These do not match the requested value section-e-natural-02. Native-call selection succeeded, but Prompt A argument accuracy did not.
- The actual WebUI approval card appeared with Allow once, Always allow in this chat, and Deny controls. Allow once was clicked in the WebUI. The Tool event completed and returned the exact supplied values; the assistant produced a final answer that accurately described the returned result. This verifies the browser-owned approval/result/final-answer path, but it does not turn the argument mismatch into a Prompt A pass.
- After completion, the Worker entered sleeping state. At 20:10:28 the log recorded "CPU-only worker marked sleeping; model remains resident in RAM" followed by the deferred warning "Could not sleep model qwen2.5-0.5b-instruct-q4_k_m after its Tool turn lease ended."

### Prompt B: first browser-owned attempt exposed CPU policy loss on Worker replacement

- Fresh conversation: bf56f2b8466f4e509a1c0f1b65b1492d.
- Fixture availability was confirmed for that conversation before submission.
- The model had originally been loaded with a per-load gpu=off override. After the Worker slept, the Prompt B request caused Manager to stop Worker PID 2866 and start replacement Worker PID 3505.
- The replacement Worker used --n-gpu-layers 25 and the API model list reported gpu_policy="auto". This violated the CPU-only requirement even though the previous Worker had been CPU-only.
- Request ID: 1655046550847489. The request failed before inference with "Cannot dispatch a model turn to an inactive Worker." No Tool event was created and no native call was emitted.
- The GPU-backed replacement was immediately unloaded through the API. The model returned to registered/no-Worker state and GPU use returned to 251 MiB used / 3757 MiB free.
- Finding: the per-load gpu=off override was not retained when Manager replaced the Worker after sleep. The replacement used the active global runtime configuration instead. Do not rely on a one-time per-load override for a multi-turn Sleep/Wake test.

### Session-only CPU policy correction

- With the model fully unloaded and no retained Worker process, applied PATCH /v1/config with {"gpu_offload":"off"}. API returned scope="runtime_session"; subsequent GET /v1/config reported gpu_offload="off".
- This was a session-only runtime setting. No Save override action was used, no TOML file was edited, and the pre-existing local M config/default.toml modification was preserved.
- The model was then loaded without a per-load gpu field. The new Worker PID 3709 command included --n-gpu-layers 0; /v1/models reported gpu_layers=0 and gpu_policy="off". GPU telemetry before/after load: 225 MiB used / 3783 MiB free, then 333 MiB used / 3675 MiB free.
- The Phase 2 execution plan has been updated: apply and verify session-only gpu_offload=off before every test campaign's first model load. If the API restarts, reapply it before loading. Verify --n-gpu-layers 0 on every Worker start.

### Prompt B: fresh CPU-session browser-owned attempt

- Dedicated conversation: 75e2e030fb0e4d0abc08edecf0cd8594, title "Section E Phase 2 | Qwen Instruct | Prompt B CPU-session".
- Fixture runtime was already running. The chat-scoped availability override was explicitly activated for this conversation and rechecked immediately before submission: available=true, chat_override=true, dependencies_ready=true.
- Session-only config reported gpu_offload="off". The actual Worker PID 3709 command included --n-gpu-layers 0; API model state reported gpu_layers=0, gpu_policy="off", worker_quarantined=false.
- Exact Prompt B:
  Use the tool provided and echo a random message. You must call the available Echo test input tool, not answer in text. Set its message argument to "section-e-explicit-02". After the tool returns, tell me the exact message it echoed.
- Submitted through the actual WebUI composer and Send action with max_tokens=512, temperature=0.7, top_p=0.95, reasoning_budget_tokens=256.
- Request ID: 1655046550847490. Worker turn ID: turn-auneTgyLfmtJF-2VjFlyYIBR. User message ID: fb74e28d63f5441baa80d146ff53dfb6.
- Genuine structured native Tool-call ID: b0KYyXYQn8clcYA1wuxhllkOXGPXFwMk. Durable Tool-event ID: 9e6d27672d2b4b898686650afaba5da1.
- Actual arguments: message="section-e-explicit-02", label="". The required message argument matched exactly; label is optional.
- The WebUI approval card appeared and Allow once was clicked through the actual UI. The Tool event completed and returned message="section-e-explicit-02". The assistant final answer identified the exact echoed message. Request status was completed and worker_turn_completed=true.
- After completion, Worker PID 3709 entered sleeping state while retaining gpu_layers=0 and gpu_policy="off". At 20:14:06 the log again recorded "CPU-only worker marked sleeping; model remains resident in RAM" followed by "Could not sleep model qwen2.5-0.5b-instruct-q4_k_m after its Tool turn lease ended." This is the same deferred misleading warning; it did not prevent the Worker from reaching sleeping state.
- A non-inference load/wake control check was then performed while the Worker was sleeping and the session-only policy remained off. POST /v1/models/load returned HTTP 200; Worker PID 3709 was retained and reported running with --n-gpu-layers 0, gpu_layers=0, gpu_policy="off". POST /v1/models/sleep then returned retained=true; the same PID returned to sleeping state with zero GPU layers. This verifies the explicit load/wake control path remains CPU-only under the session policy. It does not retest automatic chat-request wake after sleep.

### Disposition

- Qwen Instruct Prompt A: genuine native Tool call and WebUI approval/result/final-answer path verified; argument accuracy mismatch, so Prompt A is not a full pass.
- Qwen Instruct Prompt B: **PASS** for genuine native Tool-call selection, exact required message argument, WebUI approval, Tool result, and final assistant answer.
- CPU-only policy: per-load gpu=off alone is insufficient across Worker replacement. Session-only gpu_offload=off is now applied in the current API process and was verified on the actual Worker command, including after the explicit load/wake control check.
- The automatic chat-request wake path after sleep remains a separate unresolved observation because the earlier request failed before inference. Do not claim that issue is fixed based solely on the explicit load/wake control check.
- The Manager warning after a Tool-turn lease ends reoccurred at 20:10:28 and 20:14:06 despite logs and API state confirming that the CPU-only Worker was sleeping. Keep this as the previously deferred logging/state-reporting issue; no code change was made.
- Qwen Coder Prompt A/B remain untested. Phase 2 is therefore still in progress. Do not proceed to Phase 3.
- Final cleanup: Qwen Instruct model unloaded; mock-test-tool runtime stopped; Chrome Headless closed. API remains healthy with no model Worker or plugin runtime running. GPU telemetry: 271 MiB used / 3737 MiB free.
- The session-only gpu_offload=off setting remains active in this API process. If the API is restarted, reapply it before any further model load. The local config file was not changed by this test campaign.


## Revised Phase 2: Qwen Coder Prompt A/B CPU-only WebUI results (2026-12-17)

This later entry supersedes the earlier Phase 2 disposition immediately above, which was written before Qwen Coder Prompt A/B were tested. The earlier Instruct results remain unchanged.

### CPU-only setup and model selection

- API remained healthy on `vmm-sleep-wake`; no API restart occurred during this run.
- The session-only runtime setting was checked before model load and before each prompt: `gpu_offload=off`. No Save override was used and no TOML file was edited. The pre-existing local `M config/default.toml` change was preserved.
- Exact model: `qwen2.5-coder-3b-instruct-q4_k_m`, `/home/hramos/models-tmp/qwen2.5-coder-3b-instruct-q4_k_m.gguf`; no projector.
- Chrome Headless 158.0.8127.91 was launched from the exact path specified in the plan. Both prompts were entered through the actual WebUI composer and Send action.
- The mock fixture runtime was running as PID 4255. For each fresh conversation, `mock-test-tool` / `test_tool` was explicitly activated and immediately rechecked: `available=true`, `chat_override=true`, `dependencies_ready=true`.
- Coder Worker PID 4481 used `--n-gpu-layers 0`; `/v1/models` reported `gpu_layers=0`, `gpu_policy="off"`, `worker_quarantined=false`. GPU telemetry after Coder load: 443 MiB used / 3565 MiB free. During/after the two prompts, telemetry remained below 700 MiB used; no model GPU layers were enabled.
- Coder GGUF template metadata previously captured for this campaign: `general.name=Qwen2.5 Coder 3B Instruct AWQ`, architecture `qwen2`, template length 2507, SHA256 `cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f`. The live llama.cpp-selected template/capabilities are still not exposed by the current public API; record this as an inspection gap, not as verified live template identity.

### Invalid setup attempt: default model selected instead of Coder

- Initial conversation: `31e460b02fed465a94c5364a1a24e8b9`, title `Section E Phase 2 | Qwen Coder | Prompt A CPU-session`.
- The composer model picker was left on its blank active/default placeholder. The resulting request targeted the registry default `qwen2.5-0.5b-instruct-q4_k_m`, not Qwen Coder. Do not count this as a Coder Prompt A attempt.
- Request ID `1655046550847491`; turn ID `turn-cdFWX_vtTfLkpPpXwiJXTxim`; user message ID `20e4b0a0141d4c77abe21ab63cb617bc`.
- The request failed with `Cannot dispatch a model turn to an inactive Worker.` The Manager started a CPU-only Instruct Worker (PID 4797, `--n-gpu-layers 0`) but the turn was not dispatched. No Tool event was created.
- For valid Coder attempts, a fresh conversation was used and the exact Coder registry model was explicitly selected in the WebUI composer before Send.

### Prompt A: natural request, explicit Coder selection

- Dedicated conversation: `6286262c0c6346a5929e4f33908fba47`, title `Section E Phase 2 | Qwen Coder | Prompt A explicit CPU`.
- Exact Prompt A:
  `I need you to echo the value section-e-natural-02 using the available Echo test input tool. Return the tool result in your answer.`
- Session config was `gpu_offload=off`; Coder Worker PID 4481 was awake with `--n-gpu-layers 0`, `gpu_layers=0`, `gpu_policy="off"`. Fixture availability was rechecked immediately before submission.
- Request ID `1655046550847492`; Worker turn ID `turn-7s_b-VKzmRQwBkTSKUjdCQms`; user message ID `22c57f1c313a4ab6987a4c38f7408529`.
- Request completed with `worker_turn_completed=true`. The assistant returned a fenced JSON code block containing the fixture function name and `arguments.message="section-e-natural-02"`. The request result reported `tool_calls=[]`.
- No structured native Tool-call event was emitted, no durable Tool event was created (conversation Tool-event count 0), and no WebUI approval card appeared. The JSON-looking text was ordinary assistant output and was not dispatched.
- **Result: FAIL** for native Tool-call selection. The text happened to contain the requested argument, but that is not a native call.

### Prompt B: explicit native-call request, automatic CPU-only wake

- Dedicated conversation: `fceeafbab5234970b0edd0edaaac3195`, title `Section E Phase 2 | Qwen Coder | Prompt B CPU wake`.
- Before submission, Coder Worker PID 4481 was confirmed sleeping and retained. Session config remained `gpu_offload=off`; API reported `gpu_layers=0`, `gpu_policy="off"`. Fixture availability was rechecked immediately before submission.
- Exact Prompt B:
  `Use the tool provided and echo a random message. You must call the available Echo test input tool, not answer in text. Set its message argument to "section-e-explicit-02". After the tool returns, tell me the exact message it echoed.`
- The exact Coder model was explicitly selected in the WebUI composer. Request ID `1655046550847493`; Worker turn ID `turn-PD5zIJlukhm0Ejp-VtJxBBVD`; user message ID `3476401ee3cc4134bcd700dd18fad167`.
- Automatic chat-request wake succeeded under the session CPU-only policy. Logs show `Reusing retained CPU-only worker` and `CPU-only worker marked awake`; the retained Coder Worker PID 4481 was reused. No replacement Worker was started. Its command continued to include `--n-gpu-layers 0`.
- Request completed with `worker_turn_completed=true`. The assistant returned a fenced JSON code block containing the fixture function name and `arguments.message="section-e-explicit-02"`. The request result reported `tool_calls=[]`.
- No structured native Tool-call event was emitted, no durable Tool event was created (conversation Tool-event count 0), and no WebUI approval card appeared. The JSON-looking text was ordinary assistant output and was not dispatched.
- **Result: FAIL** for native Tool-call selection, despite the exact requested value appearing in the text.
- After completion, the same Worker returned to sleeping state. At 20:29:24 the log again emitted `Could not sleep model qwen2.5-coder-3b-instruct-q4_k_m after its Tool turn lease ended`, immediately after `CPU-only worker marked sleeping; model remains resident in RAM`.

### Revised Phase 2 disposition

- Qwen Instruct Prompt A remains a native call with incorrect arguments, not a full pass.
- Qwen Instruct Prompt B remains a **PASS**: genuine structured native call, exact required message argument, actual WebUI Allow once, completed Tool result, and final assistant response.
- Qwen Coder Prompt A and Prompt B are both **FAIL**: the model printed function-call-shaped JSON as ordinary assistant text. Neither request emitted a native call, Tool event, or approval card. Do not treat either as a Tool-call pass.
- **Phase 2 overall: PASS with model-specific failures.** The phase's minimum native-call acceptance condition was met by Qwen Instruct Prompt B. Qwen Coder is not a qualifying model for later phases. The selected llama.cpp template remains an explicitly recorded runtime-inspection gap.
- **CPU-only automatic chat wake: PASS for Qwen Coder.** Prompt B began with the retained Coder Worker asleep; Manager reused and woke the same CPU-only Worker, inference completed, and the Worker returned to sleeping state. The earlier inactive-Worker failure targeted Instruct rather than Coder, so it is not evidence against this successful Coder wake observation.
- The deferred post-Tool-turn sleep warning reoccurred for Coder at 20:28:25 and 20:29:24, while the Worker logs/API state confirmed sleeping. Extend the existing deferred issue record to include `qwen2.5-coder-3b-instruct-q4_k_m`; no code change was made.
- Phase 3 has not started. Its eligible model is Qwen Instruct, based on the Prompt B pass. Preserve the CPU-only session policy and verify it again before any Phase 3 model load. Do not proceed to Phase 4 until Phase 3 is completed.
- Final cleanup: both Qwen Workers were unloaded and are no longer running; `mock-test-tool` was stopped cleanly; Chrome Headless was closed. API PID 2651 remains healthy. Runtime-session `gpu_offload=off` remains active. Final GPU telemetry: 431 MiB used / 3577 MiB free. No llama-server, mock fixture, or Chrome process remains.


## Revised Phase 3: Chrome Headless Qwen Instruct Allow-once result (2026-12-17)

### Preflight and CPU-only model state

- API remained healthy at `http://127.0.0.1:8765/`, process PID 2651. No API restart occurred during this phase.
- Before model load, GET `/v1/config` reported `gpu_offload=off`. The setting was rechecked and remained off. No Save override was used and no TOML file was edited; the pre-existing local `M config/default.toml` modification was preserved.
- Chrome binary path was verified executable: `/home/hramos/.cache/puppeteer/chrome/linux-158.0.8127.91/chrome-linux64/chrome`. Version: Google Chrome for Testing 158.0.8127.91. CDP reported `HeadlessChrome/158.0.0.0`; page URL was `http://127.0.0.1:8765/`.
- Dedicated saved conversation: `dc794ec8a982416cbee032fdc2df99ac`, title `Section E Phase 3 | Qwen Instruct | Headless Allow`.
- Exact model: `qwen2.5-0.5b-instruct-q4_k_m`, GGUF `/home/hramos/models-tmp/qwen2.5-0.5b-instruct-q4_k_m.gguf`; no projector.
- Qwen Instruct Worker PID 5834 was loaded under the session CPU-only policy. Its actual command included `--n-gpu-layers 0`; `/v1/models` reported `gpu_layers=0`, `gpu_policy="off"`, `worker_quarantined=false`. GPU telemetry: before load 232 MiB used / 3776 MiB free; after load 314 MiB used / 3694 MiB free; after inference 331 MiB used / 3677 MiB free.
- The mock fixture runtime PID 5805 was running. In the exact Phase 3 conversation, `mock-test-tool` / `test_tool` availability was rechecked immediately before submission: `available=true`, `chat_override=true`, `dependencies_ready=true`.
- The WebUI model picker explicitly selected `qwen2.5-0.5b-instruct-q4_k_m`. The Thinking panel stated that the model/template does not expose a separate reasoning channel and a separate Thinking budget cannot be applied. The captured request generation options were `max_tokens=512`, `temperature=0.7`, `top_p=0.95`, and `reasoning_budget_tokens=256`; the UI did not expose a usable separate Thinking control for this model.

### Browser-owned WebUI scenario

- Exact prompt submitted through the actual WebUI composer and Send action:
  `Call the available Echo test input tool now. Set its message argument to "section-e-headless-allow-01". Do not write JSON in your answer. After receiving the tool result, explain what it returned.`
- Request ID `1655046550847494`; Worker turn ID `turn-H5ITjO1C_oHZA_Oyv6rzQDkS`; user message ID `46e62eebd02b472b8497f62e9c00d831`; final assistant message ID `c7890e8e2f8341229ede22928ce115a9`.
- Worker emitted a genuine structured native call. Tool-call ID `52VKEfbtyb5QmgCV03fs667c2kCQMoQL`; internal function name `tool_be1b049672019e9cea94f32b`; resolved fixture action `mock-test-tool` / `test_tool` / `echo`. Exact arguments: `{"message":"section-e-headless-allow-01"}`.
- Durable Tool-event ID `4cffffc3269d41828535ea265a4d64b0`; initial status `awaiting_approval`. The live WebUI card appeared in the active conversation with the exact arguments and Allow once / Always allow in this chat / Deny controls.
- All three approval controls were visible within the browser viewport when the card appeared. However, `document.activeElement` was the page body and none of the approval buttons had keyboard focus. This is recorded as an approval-focus/accessibility observation; no code was changed during acceptance testing.
- **Allow once** was selected through the visible WebUI control. The application log recorded `POST /v1/plugins/approvals/resolve` returning HTTP 200. The durable event transitioned to `completed` exactly once. Stored result: `message="section-e-headless-allow-01"`, `label=null`, `fixture="mock-test-tool"`; no error was stored.
- The same Worker turn ID resumed after approval. The Worker PID remained 5834 throughout the inference/approval/resumption sequence; it did not get replaced. The same turn completed with the assistant response:
  `The Echo test input tool returned the message "section-e-headless-allow-01" without label. The fixture name is "mock-test-tool". The tool was able to generate this result locally by the harmless test fixture.`
- The live card updated to `Completed` without reloading or changing conversations. The conversation contains exactly one user message and one final assistant message for this request. Request status is `completed`, `worker_turn_completed=true`, and the final request result contains the correct response.
- Worker state was awake during inference and approval. The final assistant result was logged at 20:40:21; `Inference request 1655046550847494 completed` followed, then at 20:40:22 the CPU-only Worker was marked sleeping while remaining resident in RAM. API state confirmed the same PID 5834 was sleeping with `gpu_layers=0`, `gpu_policy="off"`. Queue state returned to zero running and zero queued.

### Correlated application log evidence

- 20:39:17: request `1655046550847494` started for Qwen Instruct; Manager-to-Worker and backend-to-llama IPC traces show the exact user prompt and Tool catalog.
- 20:39:23: `llama_ipc_event` and `worker_event` both reported `type="tool_call"`, Tool-call ID `52VKEfbtyb5QmgCV03fs667c2kCQMoQL`, exact message argument. API logged receipt of the native call.
- 20:40:14: after the WebUI Allow once action, API logged `POST /v1/plugins/approvals/resolve` HTTP 200 and the Worker received the `inference` continuation status for the same turn.
- 20:40:21: backend result and Worker final event both reported `status="completed"` with the correct assistant response; Manager logged request completion.
- 20:40:22: Worker logged `CPU-only worker marked sleeping; model remains resident in RAM`, immediately followed by the previously deferred warning `Could not sleep model qwen2.5-0.5b-instruct-q4_k_m after its Tool turn lease ended`. API state nevertheless confirmed the Worker sleeping. This adds another occurrence to the existing deferred warning issue; no code change was made.

### Revised Phase 3 disposition

- **Phase 3: PASS with an approval-focus observation.** Browser-owned submission, genuine native Tool call, exact arguments, visible approval card, Allow once, exactly-once Tool completion, same-turn continuation, correct final answer, live terminal card update, and post-completion Sleep were verified.
- Approval visibility was verified, but automatic keyboard focus was not: no approval button was focused when the card appeared. Keep this as a separate UI accessibility observation for later review; it did not prevent the Allow once action or end-to-end turn completion.
- CPU-only execution was verified on the actual Worker command and API model state before/during/after the turn. Same Worker PID 5834 was retained and slept after completion.
- The deferred Manager Sleep warning reoccurred at 20:40:22 despite the Worker and API confirming sleeping. Extend the existing deferred issue; do not fix it as part of this acceptance phase.
- **Phase 5 is next.** Use Qwen Instruct and the browser-owned WebUI path for two sequential native Echo calls in one saved conversation. The session-only `gpu_offload=off` setting remains active; if the API restarts, reapply and verify it before any model load.


## Revised Phase 4: Qwen Instruct Deny and controlled Tool-failure continuation (2026-12-17)

### Preflight and runtime state

- API remained healthy at `http://127.0.0.1:8765/`, process PID 2651. No API restart occurred.
- Before both scenarios, GET `/v1/config` reported session-only `gpu_offload=off`. No Save override was used and no TOML file was edited; the pre-existing local `M config/default.toml` change was preserved.
- Exact model: `qwen2.5-0.5b-instruct-q4_k_m`, GGUF `/home/hramos/models-tmp/qwen2.5-0.5b-instruct-q4_k_m.gguf`; no projector. The model reports no separate reasoning-channel, reasoning-budget, or Thinking-toggle support.
- Retained Qwen Instruct Worker PID 5834 was sleeping before each scenario. Its actual command included `--n-gpu-layers 0`; API state reported `gpu_layers=0`, `gpu_policy="off"`, `worker_retained=true`. The same PID was reused for both requests and returned to sleeping after each.
- Chrome Headless used the verified binary `/home/hramos/.cache/puppeteer/chrome/linux-158.0.8127.91/chrome-linux64/chrome`, Google Chrome for Testing 158.0.8127.91; CDP identified `HeadlessChrome/158.0.0.0`. WebUI page: `http://127.0.0.1:8765/`.
- Request generation options for both scenarios: `max_tokens=512`, `temperature=0.7`, `top_p=0.95`, `reasoning_budget_tokens=256`. Thinking remained unavailable as a separate model capability.
- The installed `mock-test-tool` fixture was already active (sandbox process PID 5805). Its start helper returned HTTP 409 `plugin_already_active`, correctly indicating that the existing process may still be active. It was not restarted. Global availability and each new conversation's chat override were explicitly enabled; both returned `available=true`, `chat_override=true`, `dependencies_ready=true`.
- GPU telemetry before Phase 4 inference: 380 MiB used / 3716 MiB free. After both scenarios: 409 MiB used / 3599 MiB free.

### Scenario A: Deny

- Dedicated saved conversation: `20d3c0c4f8d24eee8c4cfb838d13b762`, title `Section E Phase 4 | Qwen Instruct | Deny`.
- Exact prompt submitted through the actual WebUI composer and Send action:
  `Call the available Echo test input tool now. Set its message argument to "section-e-deny-02". Do not write JSON in your answer. After receiving the Tool outcome, explain what happened.`
- Request ID `1655046550847495`; Worker turn ID `turn-HvJmtpvGG6xGjBeJvsRMWptA`; user message ID `9ec83d6e8d804f8da4c3994cc48b0453`.
- A genuine structured native call was emitted. Tool-call ID `yCgMsHmp65DTNnXagEGYOCNqoEEAKzeB`; internal function name `tool_bfce91c3f91949f9aace65a3`; resolved fixture action `mock-test-tool` / `test_tool` / `echo`. Arguments: `{"message":"section-e-deny-02","label":"test_label"}`. The required message matched exactly; the model also supplied optional label `test_label`.
- Durable Tool-event ID `a72beb907f594ba98329272e7321f516`; initial status `awaiting_approval`. The live approval card appeared with Allow once / Always allow in this chat / Deny controls.
- **Deny** was selected through the visible WebUI control. The durable event transitioned to `cancelled`; persisted error: `{"code":"user_denied","message":"The user denied this Tool action."}`. The matching model-facing Tool protocol contained the same `user_denied` code and message. The fixture action was not executed.
- The same Worker turn resumed and completed. Request status `completed`, `worker_turn_completed=true`; assistant message ID `879a11ffb5df4e268582c5c2ac3f896e`. Final response:
  `The Tool action for Echo test input tool has been successfully executed. However, it has been set to test the user denied action. The error message "The user denied this Tool action." indicates that the user has rejected the Tool action.`
- The response correctly identified the denial but opened with the contradictory phrase "successfully executed". Record this as a model wording observation; the durable event and model-facing Tool result unambiguously show that the action was denied, not executed.
- The conversation contains exactly one user message and one final assistant message. The live card updated to `Cancelled`. Queue returned to zero running and zero queued.

### Scenario B: controlled Tool failure

- Dedicated saved conversation: `177b51fc71f94dbfab730aaf13bf603a`, title `Section E Phase 4 | Qwen Instruct | Controlled Failure`.
- Exact prompt submitted through the actual WebUI composer and Send action:
  `Call the available Return a controlled test failure tool now. Do not simulate the call in text. After receiving the Tool outcome, explain what happened.`
- Request ID `1655046550847496`; Worker turn ID `turn-JQXmsflnRDOuLyR3nzSAuXXn`; user message ID `19e3eab8542446ecb528ccf9fafba2ce`.
- A genuine structured native call was emitted. Tool-call ID `SS1a5SO9ghTytjvc0riaqea8YxREeb7S`; internal function name `tool_946ef2477907a3433b4104cb`; resolved fixture action `mock-test-tool` / `test_tool` / `controlled_failure`. Actual arguments: `{"reason":"The input message is missing."}`. The model supplied this optional reason even though the prompt did not specify one.
- Durable Tool-event ID `716408d96c774b1fb01271060c5ee1c4`; initial status `awaiting_approval`. The live approval card appeared and **Allow once** was selected through the WebUI.
- The fixture genuinely executed its controlled-failure action. The durable event transitioned to `failed` with error code `mock_test_failure` and message `Tool action reported failure.`. The model-facing Tool protocol returned `{"error":{"code":"mock_test_failure","message":"Tool action failed."}}`. This is the fixture's configured failure outcome, not a simulated assistant-text response or an argument-validation failure.
- The same Worker turn resumed and completed. Request status `completed`, `worker_turn_completed=true`; assistant message ID `0e5c983a0667444d83681cfbcc0a8fb3`. Final response:
  `The tool returned a mock test failure for the input message. The error message indicates that the input message is missing.`
- The conversation contains exactly one user message and one final assistant message. The live card updated to `Failed`. Queue returned to zero running and zero queued.

### Correlated application log evidence and post-turn state

- 20:52:57: request `1655046550847495` started; Manager-to-Worker and backend-to-llama traces contained the exact prompt and Tool catalog.
- 20:53:02: llama.cpp, Worker, and API all recorded the native Echo call and exact `section-e-deny-02` message argument. The Worker then reported `waiting_for_tool_results`.
- 20:53:25: the same request/turn returned to inference after the Deny result. At 20:53:30 the backend and Worker both reported `completed`; at 20:53:31 the Worker logged `CPU-only worker marked sleeping; model remains resident in RAM`, immediately followed by the deferred Manager warning.
- 20:54:32: request `1655046550847496` started; Manager-to-Worker and backend-to-llama traces contained the exact prompt and Tool catalog.
- 20:54:36: llama.cpp, Worker, and API all recorded the native `controlled_failure` call and its `reason` argument. The Worker then reported `waiting_for_tool_results`.
- 20:54:49: the same request/turn returned to inference after the controlled failure result. At 20:54:51 the backend and Worker both reported `completed`; the Worker logged `CPU-only worker marked sleeping; model remains resident in RAM`, immediately followed by the deferred Manager warning.
- After both requests, API model state confirmed the same retained Worker PID 5834 sleeping with `gpu_layers=0`, `gpu_policy="off"`. Queue state: zero running, zero queued; no Worker error. GPU telemetry: 409 MiB used / 3599 MiB free.
- The Manager warning reoccurred at 20:53:31 and 20:54:51 despite the Worker confirming Sleep and the API reporting the Worker sleeping. This extends the existing deferred issue; no code change was made.
- Chrome Headless was closed at the phase boundary. The mock fixture was intentionally left running for the remaining campaign. API PID 2651 remains healthy. No source code or runtime behavior was changed during acceptance testing.

### Revised Phase 4 disposition

- **Scenario A: PASS.** Deny produced a persisted `cancelled` Tool event with `user_denied`; the same model turn resumed and produced one final answer. The assistant wording included an inaccurate "successfully executed" phrase despite correctly explaining the denial.
- **Scenario B: PASS.** The fixture's controlled-failure action actually ran and returned `mock_test_failure`; the durable event and model-facing Tool result agree on the failure code. The same model turn resumed and produced one final answer.
- **Phase 4: PASS.** Both required paths were exercised through the browser-owned WebUI using Qwen Instruct. Each produced one native call, one approval decision, one terminal Tool event, same-turn continuation, and one final assistant answer. CPU-only Worker reuse and post-turn Sleep were verified.
- The repeated Manager Sleep warning remains deferred. Do not interrupt the next acceptance phase to investigate it.
- **Phase 5 is next:** test two separate Echo calls in successive user turns in the same saved conversation, verifying that the first turn's persisted assistant Tool-call/result protocol is reconstructed correctly for the second turn. Reapply and verify `gpu_offload=off` if the API restarts before any model load.


## Revised Phase 5: repeated Tool use across separate turns in one conversation (2026-12-17)

### Preflight and runtime

- API remained healthy, PID 2651. GET /v1/config reported session-only gpu_offload="off"; no API restart, TOML edit, or Save override occurred. The pre-existing local M config/default.toml change was preserved.
- Exact model: qwen2.5-0.5b-instruct-q4_k_m; retained Worker PID 5834. Before the test it was sleeping; actual Worker command/policy remained CPU-only (--n-gpu-layers 0, API gpu_layers=0, gpu_policy="off"). The same PID served both turns.
- Chrome Headless used /home/hramos/.cache/puppeteer/chrome/linux-158.0.8127.91/chrome-linux64/chrome, Google Chrome for Testing 158.0.8127.91; CDP port 9222. The same WebUI page and conversation were used for both submissions.
- Fixture mock-test-tool was already installed and running; it was not restarted. Global availability and the new conversation's chat override were explicitly enabled and verified.
- Dedicated saved conversation: 1af7d621fd864b2da20f628696f4a720, title "Section E Phase 5 | Qwen Instruct | Repeated Tool Turns". It was pinned to keep it visible in the WebUI. No conversation switch or model switch occurred between turns.
- Both requests used max_tokens=512, temperature=0.7, top_p=0.95, reasoning_budget_tokens=256. The model/template does not expose a separate reasoning channel or Thinking control.

### Turn 1: PASS

- Exact prompt submitted through the WebUI composer and Send action:
  "Call the available Echo test input tool. Set message to \"section-e-repeat-turn-01\" and label to \"first\". You must call the tool now, not describe JSON or XML. After the tool returns, tell me exactly what it returned."
- Request ID 1655046550847497; Worker turn ID turn--6NI5uFEARZKPf50zyzY5YuN; user message ID 3502c8a4ec784977801348caab2b5559.
- Genuine native Echo call ID 1ouyxgsjKmA6E7YPCr8Hyz1KixRIYCG8; internal function tool_204345e4bb89d9bae80edf0b; exact arguments {"message":"section-e-repeat-turn-01","label":"first"}.
- Durable Tool-event ID e0ca265a9d5d4aa9a7f55084afebdad9. The live approval card appeared; Allow once was selected. Event completed with exact result: {"message":"section-e-repeat-turn-01","label":"first","fixture":"mock-test-tool","note":"This result was generated locally by the harmless test fixture."}.
- Assistant final message ID c52699e3114045f5b5ae8f5fb2c69320; request status completed, worker_turn_completed=true. Final answer correctly repeated the message and label.
- Persisted assistant message contains a native assistant tool_calls protocol entry followed by a matching tool result entry using the same Tool-call ID. This is the protocol pair later supplied to Turn 2.

### Turn 2: FAIL on native Tool selection

- Only after Turn 1's final answer and completed Tool event were visible, a second user message was submitted through the same WebUI composer in the same conversation:
  "Call the available Echo test input tool again. Set message to \"section-e-repeat-turn-02\" and label to \"second\". You must make a new native Tool call now. Do not repeat or describe the previous call. After the tool returns, tell me exactly what it returned."
- Request ID 1655046550847498; Worker turn ID turn-aZmTsnXXfks2dGF8LpST3iZN; user message ID bd4d1120f7b8438d84df8281a97c9303.
- The model emitted a genuine native call, but selected the wrong available action: controlled_failure, not the requested Echo action. Tool-call ID qnFJ3ECbiChByR8LTDW1jEzAh5pQcbBj; internal function tool_96b753977e5510ed67b3a212; arguments {"reason":"This is a new test case for a native tool."}. The available Echo function was tool_1821340bb4b624354618cf51; the model did not call it.
- Durable Tool-event ID 1bdb52ee1e744fdea90e8b97c8e67a6e, action controlled_failure, arguments above. The live approval card appeared. Deny was selected, so the unintended controlled-failure fixture action was not executed. Event transitioned to cancelled with user_denied.
- The same Worker turn resumed and completed. Request status completed, worker_turn_completed=true; assistant message ID 09164ab611134eec82212392cad3c358. The final answer reported the denial. The conversation contains one final assistant message for Turn 2.
- This is a genuine failure of the required Turn 2 behavior: it did not make the requested second Echo call with section-e-repeat-turn-02 / second. Do not retry in this conversation. The full conversation, request, Tool event, and Worker trace remain intact.

### Persisted protocol reconstruction: PASS

- The Turn 2 /v1/requests/1655046550847498 structured_messages and correlated manager_to_worker and backend_to_llama_ipc traces contain this exact ordered sequence:
  1. Turn 1 user prompt.
  2. Turn 1 assistant message with native tool_calls, including call ID 1ouyxgsjKmA6E7YPCr8Hyz1KixRIYCG8.
  3. Matching Tool result carrying that same tool_call_id and the exact first Echo result.
  4. Turn 1 final assistant answer.
  5. Turn 2 user prompt.
- The previous Tool-call/result pair was neither missing nor cross-linked. The second model call used a fresh Tool-call ID. The actual request trace therefore demonstrates that the saved native protocol was reconstructed and passed to the Worker in the correct order.
- The observed Turn 2 failure is model/tool selection: Qwen selected the available controlled-failure function despite the explicit Echo request. This live result does not establish that protocol reconstruction caused the wrong selection. No code change or retry was made.

### Correlated completion, Sleep, and cleanup

- 20:58:02: request 1655046550847497 started; Manager and backend traces contained the first user prompt and both available Tool definitions.
- 20:58:07: native Echo call and exact arguments reached llama.cpp, Worker, and API. After Allow once, the durable event completed; 20:58:26 the Worker/backend completed the same turn and logged CPU-only worker marked sleeping; model remains resident in RAM, immediately followed by the deferred Manager Sleep warning.
- 20:58:52: request 1655046550847498 started. The Manager and backend traces contained the full five-message history above and both available Tool definitions.
- 20:58:58: llama.cpp, Worker, and API recorded the native controlled_failure call and its reason argument. After Deny, 20:59:16 the same Worker turn completed; Worker logged CPU-only Sleep and the Manager warning reoccurred immediately afterward.
- After both turns, API reported Worker PID 5834 sleeping and retained, with gpu_layers=0, gpu_policy="off"; queue had zero running and zero queued; no Worker error. GPU telemetry after the turns: 429 MiB used / 3579 MiB free.
- The deferred Manager Sleep warning reoccurred at 20:58:26 and 20:59:16 despite Worker Sleep confirmation and API sleeping state. No runtime fix was attempted.
- Chrome Headless was closed after evidence capture. The fixture was left running. API PID 2651 remained healthy. No source code or runtime behavior was changed.

### Revised Phase 5 disposition

- Turn 1: PASS. Native Echo call, Allow once, exact arguments/result, persisted protocol pair, and one final answer all verified.
- Turn 2 protocol reconstruction: PASS. The previous assistant native call, matching Tool result, final answer, and new user prompt were passed to the Worker in the correct order.
- Turn 2 required Tool action: FAIL. Qwen selected controlled_failure instead of the requested Echo function. The wrong action was denied; the same turn continued and produced one final answer.
- Phase 5 overall: FAIL. The acceptance criterion requires two separate Echo calls in successive turns in the same conversation. Only the first call met that requirement. The conversation and all evidence are preserved; no retry was performed.
- Phase 6 is next: multiple native Tool calls in one logical model turn, using a fresh conversation. The session-only gpu_offload=off remains active; reapply and verify it if the API restarts before any model load.


## Revised Phase 6: multiple Tool calls in one logical model turn (2026-12-17)

### Preflight and runtime

- API remained healthy, PID 2651. GET /v1/config reported session-only gpu_offload="off"; no API restart, TOML edit, or Save override occurred. The pre-existing local M config/default.toml change was preserved.
- Exact model: qwen2.5-0.5b-instruct-q4_k_m; retained Worker PID 5834. It was sleeping before the test and reused for the request. Actual Worker policy remained CPU-only (--n-gpu-layers 0; API gpu_layers=0, gpu_policy="off").
- Chrome Headless used /home/hramos/.cache/puppeteer/chrome/linux-158.0.8127.91/chrome-linux64/chrome, Google Chrome for Testing 158.0.8127.91; CDP port 9222.
- Fixture mock-test-tool was already installed and running; it was not restarted. Global availability and this conversation's chat override were explicitly enabled and verified.
- Dedicated fresh conversation: e66ae039cb7841b986b10ed04d9db907, title "Section E Phase 6 | Qwen Instruct | Multiple Tool Calls". The conversation was pinned and remained selected throughout.
- Exact prompt submitted through the WebUI composer and Send action:
  "In this turn, use both available tools: first call Echo test input with message \"section-e-multi-02\", then call Return a controlled test failure. Do not simulate either call in text. Wait for the actual result of each tool before giving your final summary."
- Request ID 1655046550847499; Worker turn ID turn-5oQac-UNTIzqs381iZLgLJn3; user message ID 672d04a6f44c4f6fbb50ac5e292a0951.
- Generation options: max_tokens=512, temperature=0.7, top_p=0.95, reasoning_budget_tokens=256. Separate Thinking was unavailable for this model/template.

### Native calls and approvals

- Both native calls were emitted by the same model turn, in the requested order, before the Worker entered waiting_for_tool_results:
  1. Echo call ID Bc0qDqRYy7GPnHuf5cSVzTdyjRsOlxWz; internal function tool_44751c4048d696fae5a2332c; arguments {"message":"section-e-multi-02","label":"test"}. The model added optional label "test".
  2. Controlled-failure call ID XXE7xjnlate1d7sRaOQkqKMYi1zrtYyV; internal function tool_521afbd307a636375d29cd49; arguments {"reason":"This test case has an error: no message provided"}. The model supplied this optional reason.
- Durable Echo Tool-event ID 766575ccaf6f4e4fa940656b82f5e4ac. Its live approval card appeared; Allow once was selected. Event completed with exact result {"message":"section-e-multi-02","label":"test","fixture":"mock-test-tool","note":"This result was generated locally by the harmless test fixture."}.
- Durable controlled-failure Tool-event ID a09282f8985b4418871d506c2684cff7. Its separate live approval card appeared after the Echo card had updated to Completed; Allow once was selected. The fixture action executed and event transitioned to failed with error {"code":"mock_test_failure","message":"Tool action reported failure."}.
- Both cards belonged to request 1655046550847499 and were separately rendered with their own event IDs and terminal states. The first card showed Completed; the second showed Failed.

### Result correlation and final answer

- The persisted assistant tool_protocol contains two assistant/tool pairs in order:
  1. Assistant tool call Bc0qDqRYy7GPnHuf5cSVzTdyjRsOlxWz followed by the Echo result carrying that same tool_call_id and exact Echo payload.
  2. Assistant tool call XXE7xjnlate1d7sRaOQKqKMYi1zrtYyV followed by the controlled-failure error carrying that same tool_call_id and {"error":{"code":"mock_test_failure","message":"Tool action failed."}}.
- Both durable event results and persisted protocol entries therefore correlate to the correct distinct Tool-call IDs. The controlled-failure result did not contain an Echo message.
- The same Worker turn resumed after both results and completed. Request status completed, worker_turn_completed=true. Assistant final message ID 2d96c925c3de42e6a7c989c2eda09e05.
- Final assistant answer was materially inaccurate: it described the second controlled-failure call as returning the Echo value "section-e-multi-02", despite its actual Tool result containing only mock_test_failure / "Tool action failed." It also concluded "Both tools returned results without error" while simultaneously describing the second failure. This is a model response/reporting error; the persisted Tool-event and tool_protocol data remain correctly correlated.
- Conversation contains one user message and one final assistant message. Both Tool events are terminal; no duplicate execution or cross-linked Tool-event ID was observed.

### Correlated logs, post-turn state, and cleanup

- 21:01:53: request 1655046550847499 started; Manager and backend traces contained the exact user prompt and both available Tool definitions.
- 21:02:03: llama.cpp, Worker, and API recorded both native calls in order, with distinct call IDs and arguments. Worker then reported waiting_for_tool_results.
- After the first Allow once, Echo event completed. After the second Allow once, controlled_failure event failed with mock_test_failure.
- 21:02:48: Worker/backend returned to inference after receiving both results. 21:03:02: backend and Worker recorded the final assistant answer and completed the same turn. Worker then logged CPU-only worker marked sleeping; model remains resident in RAM, immediately followed by the deferred Manager Sleep warning.
- After completion, API reported Worker PID 5834 sleeping and retained, gpu_layers=0, gpu_policy="off"; queue had zero running and zero queued; no Worker error. GPU telemetry: 269 MiB used / 3739 MiB free.
- The deferred Manager Sleep warning reoccurred at 21:03:02 despite Worker Sleep confirmation and API sleeping state. No runtime fix was attempted.
- Chrome Headless was closed after evidence capture. The fixture was left running. API PID 2651 remained healthy. No source code or runtime behavior was changed.

### Revised Phase 6 disposition

- **Native multi-call emission: PASS.** Two distinct native calls were emitted in the requested order within one logical Worker turn.
- **Approval and execution: PASS.** Both live cards were approved separately; Echo completed and controlled_failure produced the fixture's configured failure.
- **Tool result correlation: PASS.** Both persisted Tool results were associated with their own matching Tool-call IDs.
- **Same-turn continuation and final completion: PASS.** The same Worker turn resumed after both results and produced exactly one final assistant message.
- **Final result reporting: FAIL.** The assistant attributed the Echo message to the controlled-failure result and contradicted itself about whether the second call failed.
- **Phase 6 overall: FAIL against the full expected outcome.** The native multi-call lifecycle and persisted result correlation worked, but the assistant's final summary did not accurately report the second Tool result.
- **Phase 7 is next:** queue continuation and Sleep ordering. The session-only gpu_offload=off remains active; reapply and verify it if the API restarts before any model load.


## Revised Phase 7: queue continuation and Sleep ordering (2026-12-17)

### Runtime and CPU-only policy

- API PID 2651 remained healthy. GET /v1/config reported session-only gpu_offload="off". Retained Qwen Instruct Worker PID 5834 continued using gpu_layers=0 and gpu_policy="off".
- The mock-test-tool fixture remained installed and was not stopped or uninstalled.
- Chrome Headless used the verified Chrome for Testing 158.0.8127.91 binary. It was closed after Phase 7 evidence capture.
- The model/template has no separate Thinking channel or toggle.

### Scenario A: ordinary text turn, empty queue

**Initial attempt with Tools available (not counted as the clean plain-text run):**
- Conversation 7cd28acfea6f4e5cbf75a97496b171f9, request 1655046550847500, Worker turn turn-XHpnQGTnDB3umLOTQY-rxu-e.
- Prompt: "Reply with the exact identifier section-e-sleep-01 and nothing else."
- With both fixture Tools available, Qwen unexpectedly emitted a native controlled_failure call ID ZdPrbisnnPV4bu5U9BMh8YHjBESpdeWo, function tool_fd2c35b8a8d732a199b5d139, arguments {"reason":"The sleep command is not supported by the current environment"}. Durable event 35cd2b35c71746bda4276c48c45573f0 was denied through the WebUI. No fixture action executed. The same turn completed with a response describing the denied "sleep" action rather than the requested identifier.
- Worker logged Sleep at 21:05:07, immediately followed by the deferred Manager warning. This first attempt is recorded as an unexpected Tool-selection observation, not as the ordinary-text acceptance run.

**Clean ordinary-text run with Tools unavailable:**
- To isolate the normal text path, global mock-test-tool availability was disabled and the conversation override was explicitly set inactive. API confirmed global_enabled=false, chat_override=false, available=false. The fixture itself remained installed.
- Fresh dedicated conversation be4295cb76c94a4292e00bc65fa00b7f, title "Section E Phase 7A | Qwen Instruct | Plain Text Only".
- Prompt: "Reply with the exact identifier section-e-sleep-02 and nothing else."
- Request ID 1655046550847501; Worker turn ID turn-_rnhG2H4tT7DYU7u6LfMbkJL; user message ID 3193e9a7c3784928b35283e4cac31488; assistant message ID 2d85cd7d5ac042cc8ea4a8d7fb7e6deb.
- The actual request and backend trace both had tools=[]; no Tool event was created. Request completed successfully with exactly one assistant final message. Response text was "e-sleep-02", omitting the requested "section-" prefix. This is a response-accuracy defect, not a lifecycle failure.
- At 21:06:39 the Worker logged CPU-only Sleep after the final assistant answer. API reported the same retained Worker PID 5834 sleeping, gpu_layers=0, gpu_policy="off"; queue was empty. No Manager Sleep warning followed this ordinary-text turn.

### Scenario B: two queued API requests

- Tools remained unavailable for these plain-text queue requests (both request records had tools=[]).
- Two POST /v1/requests submissions were made in close succession for model qwen2.5-0.5b-instruct-q4_k_m:
  1. Request 1655046550847502, prompt "section-e-queue-01: Reply with this exact identifier."
  2. Request 1655046550847503, prompt "section-e-queue-02: Reply with this exact identifier."
- Immediately after submission, queue snapshot showed one running and one queued request. The API initially returned queued status for both submissions before Scheduler dispatch.
- Request 1655046550847502 started at 21:06:56 and completed at 21:07:01. Its response was 64 tokens and did not match the requested identifier; it repeated fragments about "02: Reply with this exact identifier" and "This is an example of how to reply with this exact identifier." It finished with EOS after 4.89 seconds.
- Request 1655046550847503 started at 21:07:01, immediately after request 7502 completed, and completed at 21:07:42. Its response used the full 512-token budget and repeated "# Reply with this exact identifier." throughout, without returning "section-e-queue-02". Finish reason was "limit" after 41.35 seconds.
- Scheduler ordering was correct: request 7502 completed before request 7503 started. Both used the same retained Worker PID 5834. Worker remained awake between the two requests; no Sleep was logged between them.
- After request 7503 completed and the queue became empty, Worker logged CPU-only Sleep at 21:07:42. API then reported the Worker sleeping, retained, gpu_layers=0, gpu_policy="off"; queue had zero running and zero queued. No Manager Sleep warning followed this queue completion.
- Both API requests completed without API/Worker errors and each has its own result record. The model's generated content did not satisfy either exact-identifier prompt. The 512-token repetition on request 7503 is recorded as a model response-quality issue, not a Scheduler ordering failure.
- Final telemetry after Phase 7: GPU 290 MiB used / 3718 MiB free; queue completed=14, failed=2, cancelled=0, running=0, queued=0.

### Revised Phase 7 disposition

- **Scenario A lifecycle: PASS.** The clean no-Tool WebUI request produced one final assistant text message, then the retained CPU-only Worker Slept with an empty queue. The model omitted the requested identifier prefix. The earlier Tools-enabled attempt unexpectedly selected controlled_failure and was denied; it is retained as a separate observation.
- **Scenario B Scheduler/Sleep ordering: PASS.** The two API requests ran sequentially on the same Worker, without Sleep between them. The Worker Slept only after the second request completed and the queue was empty.
- **Scenario B response accuracy: FAIL.** Neither response returned its requested exact identifier; the second exhausted the 512-token budget in repetitive output.
- **Phase 7 overall: PASS for the targeted Scheduler and Sleep lifecycle criteria, with model response-accuracy defects recorded.** The exact-identifier output quality is not counted as a Scheduler/Sleep failure.
- Chrome Headless was closed. API PID 2651 remains healthy; Worker PID 5834 remains retained and sleeping. Global Tool availability is currently disabled for the clean plain-text checks; the fixture remains installed and running. Restore global Tool availability before any later phase that explicitly requires live Tools.
- **Phase 8 is next:** WebUI and CLI Worker-turn parity. The session-only gpu_offload=off remains active; reapply and verify it if the API restarts before any model load.


## Revised Phase 8: WebUI and CLI Worker-turn parity (2026-12-17)

### CLI discovery and safe runtime configuration

- CLI help confirmed the supported one-shot inference command: vramd run with a required positional prompt, -m/--model, -n/--predict, --quiet, and --no-color.
- Inspection of vramd/cli/inference.py, vramd/cli/execution.py, vramd/cli/main.py, and vramd/main.py confirmed the CLI handler calls VRAMdManager.run through run_with_manager. The standalone command creates its own application Manager, and the outer run_with_manager stops it after the command. It does not attach to the already-running API Manager instance.
- The effective persistent CLI config was gpu_offload="auto", while the live API Manager had the session-only gpu_offload="off". To keep the test CPU-only without editing TOML or the user's config-overrides.json, the CLI process was launched with the supported process-scoped environment override VRAMD_GPU_OFFLOAD=off. A no-start config check confirmed the CLI process would load gpu_offload="off".
- The API's retained Worker PID 5834 was sleeping before the CLI run. Available system memory was approximately 8260 MiB; the CLI would create a separate Worker while the API Worker remained asleep.

### Executed CLI turn

- Exact command:
  `VRAMD_GPU_OFFLOAD=off .venv/bin/python -m vramd run -m qwen2.5-0.5b-instruct-q4_k_m -n 64 --quiet --no-color 'Reply exactly with: section-e-cli-01'`
- CLI Manager request ID 4207218099486720; model qwen2.5-0.5b-instruct-q4_k_m.
- CLI Manager startup completed at 21:09:56. It loaded the same four-model registry and metadata cache. The request entered Manager inference and the owned Worker lifecycle.
- CLI-owned llama.cpp Worker PID 10629 started at 21:10:02 and was ready at 21:10:04. Its actual command included --n-gpu-layers 0. During the CLI run, the API still reported its own Worker PID 5834 sleeping and retained with gpu_layers=0, gpu_policy="off". Thus there was one awake Worker; the second process was the API's sleeping retained Worker.
- CLI inference completed at 21:10:08. The CLI Worker logged CPU-only Sleep, then the CLI Manager stopped Worker PID 10629 and logged "Owned llama.cpp worker process group stopped." The CLI Manager then stopped. No CLI-owned Worker remained.
- CLI output:
  "Here is the response for section-e-cli-01:

  I'm ready to assist you with any questions or topics you have. Please let me know how I can help you today."
- The output included the requested identifier but added generic assistant text, so it did not obey the exact-output wording. The one-shot request nevertheless completed successfully with a final text result.

### WebUI/CLI lifecycle comparison

- WebUI request 1655046550847501 used the API Manager, which reused retained Worker PID 5834, completed one request, and retained that Worker sleeping in RAM.
- CLI request 4207218099486720 used a separate standalone CLI Manager and owned Worker PID 10629. It entered Manager inference, used the owned Worker over private IPC, completed, requested Sleep, and then stopped its Worker and Manager.
- Both entry points therefore use the same Manager/Scheduler/Worker-owned inference lifecycle implementation rather than calling llama.cpp directly from the UI/CLI surface.
- The standalone CLI is intentionally process-scoped: it does not reuse the API Manager instance or API Worker PID. The separate Worker was CPU-only and stopped cleanly after its turn; the API Worker remained sleeping throughout.
- No config TOML or config-overrides.json file was modified. VRAMD_GPU_OFFLOAD=off applied only to the CLI process. The API's session-only gpu_offload=off remained active.
- After CLI completion, API health remained OK; API Worker PID 5834 remained sleeping and retained with gpu_layers=0, gpu_policy="off"; API queue remained empty; no CLI Worker process remained. GPU telemetry after the CLI run: 376 MiB used / 3632 MiB free.
- The pre-existing local M config/default.toml change was preserved. No source code or runtime behavior was changed during acceptance testing.

### Revised Phase 8 disposition

- **CLI command discovery: PASS.** The documented vramd run command and its supported arguments were confirmed through CLI help.
- **CLI Worker-turn path: PASS.** The CLI used VRAMdManager.run, Manager inference, an owned Worker over private IPC, CPU-only execution, post-turn Sleep, and process cleanup.
- **WebUI/CLI lifecycle parity: PASS with process-isolation note.** Both entry points use the same Manager/Scheduler/Worker lifecycle implementation. The API and standalone CLI have independent Manager instances and Worker PIDs; the CLI Worker is stopped after the one-shot command, while the API Worker remains retained and sleeping.
- **Response exactness: OBSERVATION.** CLI output included the requested identifier but added unrelated generic text.
- **Phase 8 overall: PASS for the lifecycle parity criterion.**
- **Phase 9 is next:** reload the browser and verify historical Tool activity remains attached to its originating assistant attempt, terminal cards stay display-only, and no Tool re-executes. Global Tool availability is currently disabled after Phase 7's clean plain-text tests; Phase 9 requires no live Tool execution. Re-enable it only if a later phase explicitly needs live Tools. The session-only API gpu_offload=off remains active.


## Revised Phase 9: restore/reload and historical Tool activity (2026-12-17)

### Browser reload and Phase 5 conversation

- Chrome Headless 158.0.8127.91 was launched with a fresh browser profile and loaded the WebUI at http://127.0.0.1:8765/.
- Restored the saved Phase 5 conversation: 1af7d621fd864b2da20f628696f4a720, "Section E Phase 5 | Qwen Instruct | Repeated Tool Turns".
- The visible active conversation contained exactly four messages: user 3502c8a4ec784977801348caab2b5559, assistant final c52699e3114045f5b5ae8f5fb2c69320, user bd4d1120f7b8438d84df8281a97c9303, and assistant final 09164ab611134eec82212392cad3c358. Each appeared once in the active chat.
- Exactly two visible historical Tool cards appeared:
  - Event e0ca265a9d5d4aa9a7f55084afebdad9, request 1655046550847497, action echo, status completed.
  - Event 1bdb52ee1e744fdea90e8b97c8e67a6e, request 1655046550847498, action controlled_failure, status cancelled.
- Both cards retained their own request IDs and terminal statuses. No visible approval controls or pending approval state appeared.
- The page DOM also contains a hidden history-preview copy of these messages/cards while a conversation is selected. Visibility checks confirmed that the preview copy is hidden; the active chat contains exactly one visible copy of each message and event. This is not a duplicate visible render.

### Browser reload and Phase 6 conversation

- Restored the saved Phase 6 conversation: e66ae039cb7841b986b10ed04d9db907, "Section E Phase 6 | Qwen Instruct | Multiple Tool Calls".
- The visible active conversation contained exactly one user message (672d04a6f44c4f6fbb50ac5e292a0951) and one assistant final message (2d96c925c3de42e6a7c989c2eda09e05).
- Exactly two visible historical Tool cards appeared, both associated with request 1655046550847499:
  - Event 766575ccaf6f4e4fa940656b82f5e4ac, action echo, status completed.
  - Event a09282f8985b4418871d506c2684cff7, action controlled_failure, status failed.
- Both event cards showed their own terminal status. No visible approval controls or pending approval state appeared.

### Persistence and no-re-execution checks

- API conversation records matched the restored WebUI content. Phase 5 still contained four messages and two Tool events; Phase 6 still contained two messages and two Tool events. Tool protocol entries remained attached to their originating assistant messages.
- Both Phase 5 requests (1655046550847497 and 1655046550847498) remained completed with worker_turn_completed=true. Phase 6 request 1655046550847499 remained completed with worker_turn_completed=true.
- After both restores, API queue remained empty (zero running, zero queued); request history counts did not change; no new Tool-event IDs or request IDs appeared; terminal event states and updated_at values remained unchanged. No Tool action was re-executed.
- Global mock-test-tool availability had been disabled for Phase 7 plain-text testing and was restored to global_enabled=true after the history checks. The fixture remained installed and was not stopped or uninstalled.
- Chrome Headless was closed after evidence capture.
- API PID 2651 remained healthy. Qwen Instruct Worker PID 5834 remained retained and sleeping with gpu_layers=0 and gpu_policy="off". Queue remained empty. No source code or runtime behavior was changed.

### Revised Phase 9 disposition

- **Phase 5 history restoration: PASS.** Both user/assistant turn pairs and their completed/cancelled Tool events restored once in the active chat.
- **Phase 6 history restoration: PASS.** The one assistant attempt and its completed/failed Tool events restored once in the active chat.
- **Terminal-state rendering: PASS.** Historical cards displayed Completed, Cancelled, or Failed as persisted; no approval controls were exposed for terminal events.
- **No re-execution: PASS.** Request/event IDs and terminal states remained unchanged; queue stayed empty.
- **Phase 9 overall: PASS.**
- **Phase 10 is next:** final state capture, cleanup of campaign-owned resources only, and acceptance review. The mock fixture was already present before this campaign and must remain installed/running; do not stop or uninstall it. Global Tool availability has been restored to true. The session-only API gpu_offload=off remains active.


## Revised Phase 10: final cleanup and acceptance review (2026-12-17)

### Final runtime and resource state

- API process PID 2651 remained healthy at http://127.0.0.1:8765/health.
- API Qwen Instruct Worker PID 5834 remained retained and sleeping. API model state: state="sleeping", worker_retained=true, gpu_layers=0, gpu_policy="off". Session-only API gpu_offload="off" remained active.
- API queue final state: enabled=true, queued=0, running=0, completed=14, failed=2, cancelled=0; worker_enabled=true, worker_running=true, worker_error=null.
- A sweep of all 21 saved conversations found zero Tool events in awaiting_approval, running, or pending state. A sweep of request history found zero queued, running, or awaiting_approval requests.
- Chrome Headless was closed. Standalone CLI Worker PID 10629 had exited after its one-shot command. No Chrome or CLI-owned llama-server process remained.
- The mock-test-tool fixture was already active before this campaign. Its sandbox host PID 5805 was still running and its plugin record remained installed at version 1.0.0. It was intentionally not stopped or uninstalled. Global Tool availability was restored to true after Phase 9.
- GPU telemetry at the final pre-cleanup check: 299 MiB used / 3709 MiB free. No new GPU-offloaded model layers were used; all tested Qwen Workers used --n-gpu-layers 0.
- The pre-existing local config/default.toml modification was preserved. No config TOML or config-overrides.json file was changed during the campaign.
- All Phase 5–9 documentation commits were fetched and fast-forwarded into the local vmm-sleep-wake branch. Final local HEAD before this Phase 10 record: f26567c2. Only the pre-existing M config/default.toml modification remained in the local working tree.

### Final acceptance review

- **Targeted lifecycle outcomes passed:** revised Phases 2–4 exercised native Tool selection, approval, Deny, controlled failure, same-turn continuation, and post-turn Sleep; Phase 7 verified queue ordering and Sleep after the final queued request; Phase 8 verified the standalone CLI Manager/Scheduler/Worker lifecycle; Phase 9 verified historical Tool activity restoration and no re-execution.
- **Phase 5 remains FAIL overall:** the second user turn selected controlled_failure rather than the explicitly requested Echo action. The prior assistant Tool-call/result pair was correctly reconstructed in the request context, so the protocol reconstruction sub-check passed.
- **Phase 6 remains FAIL overall:** two native calls, separate approvals, execution, and correctly correlated Tool results all worked in one turn, but the final assistant answer attributed the first Echo result to the second controlled-failure call.
- **Response-quality observations remain:** Phase 7's ordinary and queued prompts produced incomplete/repetitive outputs despite correct request completion and queue/Sleep sequencing; Phase 8's CLI output included the requested identifier but added generic text.
- **Deferred Manager Sleep warning remains unresolved:** it recurred after Tool-turn lease completion even when Worker logs and API state confirmed the CPU-only Worker sleeping. No fix was attempted during acceptance.
- **Targeted automated boundary coverage review was not run** as part of this live-model campaign and remains separate work.
- **Final cleanup: PASS.** No pending approval, active request, or queued work remains. Campaign-owned Chrome and CLI Worker processes were closed. The pre-existing mock fixture and API process were preserved; no source code or runtime configuration files were changed.

### Campaign disposition

- **Live-model campaign: CLOSED.**
- **Final real-model acceptance: NOT COMPLETE.** Phase 5 and Phase 6 failed their required model Tool-selection/reporting criteria. These are documented findings, not silently waived failures.
- **Next work:** review/fix the Phase 5 and Phase 6 model/tool-selection/reporting failures, then rerun the affected acceptance scenarios in fresh conversations; separately perform the outstanding targeted automated boundary review. Do not retry the preserved Phase 5 conversation.

## Source investigation: Phase 5 and Phase 6 (2026-12-17)

### Code-path findings

- Tool definitions are built by `BetterVRAMdAPI._build_chat_tool_catalog` using `build_model_tool_catalog`. Only installed, chat-available actions are included. Each request receives opaque model-facing function names and a private request-scoped binding to the installed plugin/component/action identity.
- `_run_queued_stream` submits the structured conversation with `native_model_turn=true` and the request's Tool definitions. `VRAMDManager` forwards that exact structured message sequence and `request.tools` to the Worker-owned logical turn.
- The API does not infer a Tool action from assistant text. `dispatch_model_tool_calls` resolves the exact returned function name against that request's catalog snapshot before invoking anything.
- Native Tool outcomes are serialized from the actual dispatch outcome and delivered to the live Worker turn using the originating request ID, turn ID, and Tool-call ID. Approval outcomes use a pending-call map and are correlated back to the same Tool-call ID.
- Immediate and approved outcomes are accumulated as assistant Tool-call/result protocol pairs for persistence. The llama.cpp backend validates that historical Tool calls have matching Tool results before encoding the history for the next request.

### Phase 5 assessment

- The live trace established that the first turn's assistant Tool-call, matching Tool result, final answer, and second user message reached the Worker in the correct order. The second call was a genuine native call, but its selected function resolved through the second request's catalog to `controlled_failure`, not Echo.
- The API's exact catalog binding means this was not an application-side remapping of Echo to controlled_failure. The model selected the wrong available function; the application dispatched the function represented by the native call and the user denied it.
- A possible quality contributor is that model-facing function names are newly randomized per request, while historical Tool-call names remain in the conversation protocol. This is valid protocol history and is not evidence of a correctness defect, but it may add avoidable noise for a very small model. Do not change the security-oriented request-scoped binding design without a targeted experiment.
- The live acceptance record did not capture the actual template identifier or full `/props` capability snapshot for the tested Worker. Template-specific behavior therefore remains an evidence gap, not an established cause.

### Phase 6 assessment

- The API's native-call handler dispatches each event against its own call ID, serializes the corresponding actual result/error, and sends it to the registered Worker turn with that same call ID.
- The saved protocol contains two correctly paired call/result entries. The Echo result and controlled-failure error remain distinct, and the same Worker turn completed after receiving both.
- The final assistant text is taken from the Worker response. The API does not compose or rewrite the model's natural-language summary from the Tool events. The incorrect attribution and contradictory claim that both calls succeeded therefore originated in model-generated final text, not in the persisted result correlation path.

### Test coverage reviewed

- `tests/test_api_server.py` includes focused tests for native Tool dispatch/result delivery, pending approval registration, approval resolution/live-turn resume, immediate Tool protocol persistence, approved Tool protocol completion, and streamed conversation-history refresh.
- `tests/test_worker_turn_registry.py` covers delivery to the original request/turn/call, cross-request and cross-turn rejection, denial/failure forwarding, and concurrent duplicate-resolution protection.
- These tests support the correlation findings but do not establish that a real model will select the semantically correct function or accurately summarize multiple Tool results. No automated test can make that model-quality guarantee.
- The broader targeted automated boundary review remains outstanding.

### Disposition

- No source-code change is justified by the Phase 5/6 evidence reviewed so far. The observed failures are model selection and model final-answer accuracy failures; the application-side action binding and result correlation behaved correctly.
- Preserve both failed conversations. Do not retry them. Any further live comparison must use a fresh conversation and capture the exact Tool catalog, model/template capability snapshot, template identifier, generation settings, native calls, and final result.
- Phase 5/6 remain failed for acceptance purposes. This investigation does not change the overall Section E status: **NOT COMPLETE**.


## Phase 5 stronger-model rerun: Qwen3-VL (2026-12-17)

This is a fresh Phase 5 attempt, separate from the preserved failed campaign conversation. The user is reporting each step individually; do not mark the phase passed until both turns and protocol-history evidence have been checked.

### Setup and Turn 1

- Model: Qwen3-VL.
- Loading configuration: GPU auto.
- Initial state reported by user: model loaded and asleep; Echo Tool available and enabled; a new conversation was created.
- Turn 1 exact prompt:
  ```text
  Call the available Echo test input tool. Set message to "section-e-repeat-turn-01" and label to "first". You must call the tool now, not describe JSON or XML. After the tool returns, tell me exactly what it returned.
  ```
- Native approval card appeared: `test_tool · echo`.
- Arguments were exact: `message="section-e-repeat-turn-01"`, `label="first"`.
- User selected **Allow once**.
- Tool event reached terminal status **completed**.
- Exact Tool result:
  ```json
  {
    "message": "section-e-repeat-turn-01",
    "label": "first",
    "fixture": "mock-test-tool",
    "note": "This result was generated locally by the harmless test fixture."
  }
  ```
- Assistant final answer accurately reported the returned JSON.
- WebUI displayed Message ID `d696cd2feb964872b2560fae3574fbeb` for the user prompt and `ac58ea091d7246e78aca46b5e4e043ad` for the completed assistant response. Scheduler Request ID: `2852388580884483`.
- Conversation ID, Worker turn ID, native Tool-call ID, and durable Tool-event ID were not exposed in the user's report; capture them from the application/database/logs if available during final evidence review.
- **Turn 1: PASS** for native Echo selection, exact arguments, approval, execution, result, and final-answer accuracy.
- Phase 5 remains in progress. Turn 2 must be performed as a new user message in this same conversation, only after Turn 1 completion (satisfied).

### Next action

Continue with Turn 2 in the same conversation using the exact prompt specified in the Phase 5 plan. Do not create a new conversation, switch models, or retry Turn 1.


### Turn 2

- Same conversation and same Qwen3-VL model as Turn 1.
- User reports lifecycle sequence: model started asleep, awoke, inference began, native Tool call was made, result was shown, and model returned to sleep.
- Exact Turn 2 prompt:
  ```text
  Call the available Echo test input tool again. Set message to "section-e-repeat-turn-02" and label to "second". You must make a new native Tool call now. Do not repeat or describe the previous call. After the tool returns, tell me exactly what it returned.
  ```
- Native approval card appeared: `test_tool · echo`.
- Arguments were exact: `message="section-e-repeat-turn-02"`, `label="second"`.
- User reports selecting **Allow once**; Tool event reached terminal status **completed**.
- Exact Tool result:
  ```json
  {
    "message": "section-e-repeat-turn-02",
    "label": "second",
    "fixture": "mock-test-tool",
    "note": "This result was generated locally by the harmless test fixture."
  }
  ```
- Assistant final answer accurately reported the returned JSON.
- WebUI displayed Message ID `472ec8fe9695453e8a8685291c7efb50` for the user prompt and `3ebccf56365f4d2ab5b3948721f667aa` for the completed assistant response. Scheduler Request ID: `2852388580884484`.
- User reports the same sleep → wake → inference → Tool call → result → sleep lifecycle for Turn 2.
- Conversation ID, Worker turn IDs, native Tool-call IDs, and durable Tool-event IDs were not exposed in the user's report. The exact pre-Turn-2 reconstructed structured message sequence and persisted protocol pair have not yet been independently inspected.
- **Turn 2: PASS** for native Echo selection, exact arguments, approval, execution, result, final-answer accuracy, and reported lifecycle.
- **Phase 5 live behavioral scenario: PASS** based on both reported turns in the same conversation, with correct distinct arguments and successful completion.
- **Protocol-history evidence review: PENDING.** Before closing Phase 5 as fully evidenced, inspect persisted history and, if available, request/turn/event records to confirm Turn 1's assistant Tool-call and matching Tool result were reconstructed exactly once and in order before Turn 2, and verify distinct correlation IDs. Do not rerun either turn.


## Stronger-model reruns: Qwen3-VL (2026-12-17)

These fresh conversations supersede the original Qwen Instruct Phase 5/6 outcomes for the stronger-model scenario checks. The original failures remain in the historical record and were not retried or modified. Both reruns were performed by the user in the WebUI; observations and API conversation records below were supplied for verification. No source code or runtime configuration was changed.

### Phase 5: repeated Tool use across separate turns

- **Disposition: PASS, including persisted-protocol verification.**
- Conversation ID: `dc12b46148d24b1e857a8c467f5b8e93`.
- Model: Qwen3-VL, GPU Auto. Fresh conversation; same model and conversation used for both user turns.
- Turn 1:
  - User message ID: `d696cd2feb964872b2560fae3574fbeb`; assistant message ID: `ac58ea091d7246e78aca46b5e4e043ad`.
  - Scheduler request ID: `2852388580884483`.
  - Native Tool-call ID: `kEZFUnyyoD0wthHPmZEHFHVWo8nbk9O9`.
  - Exact arguments: `{"message":"section-e-repeat-turn-01","label":"first"}`.
  - Durable event ID: `a809fd67624347e6a5cc692e8263568b`; action `mock-test-tool/test_tool/echo`; status `completed`.
  - Persisted Tool result exactly matched the arguments and included fixture `mock-test-tool` and the harmless-fixture note. Assistant final answer accurately reported the result.
- Turn 2:
  - User message ID: `472ec8fe9695453e8a8685291c7efb50`; assistant message ID: `3ebccf56365f4d2ab5b3948721f667aa`.
  - Scheduler request ID: `2852388580884484`.
  - Native Tool-call ID: `mUKYpqeFEvoKKQHsZ3Ir958dXO7phrPL`.
  - Exact arguments: `{"message":"section-e-repeat-turn-02","label":"second"}`.
  - Durable event ID: `5e896b97a41e4e21afb8a6aa91a42996`; action `mock-test-tool/test_tool/echo`; status `completed`.
  - Persisted Tool result exactly matched the arguments and included the expected fixture/note. Assistant final answer accurately reported the result.
- Read-only API inspection confirmed the conversation contains exactly four messages in order: user/assistant for Turn 1, then user/assistant for Turn 2.
- Each assistant message stores a native assistant Tool call followed by a Tool result with the matching `tool_call_id`. Both calls have distinct IDs and distinct Scheduler request IDs. Both durable event records agree with their respective protocol arguments and results. No duplicate or replayed event was present.
- The user reported the lifecycle for both turns as Sleep → Awake → inference → Tool call → result → Sleep.
- The exact serialized Turn 2 Worker input payload was not captured live. Persisted history and the earlier source-path review support the history reconstruction path, but this rerun's direct verification is of the saved conversation protocol and event records.
- **Phase 5 Qwen3-VL rerun: PASS.** Two distinct Echo calls across successive turns, exact arguments/results, accurate final answers, and persisted protocol/event correlation all verified.

### Phase 6: multiple Tool calls in one logical turn

- **Disposition: PASS, including persisted-protocol verification.**
- Conversation ID: `4decc22fb03948e3932e1de40cc3f53f`.
- Model: Qwen3-VL. Fresh conversation; both calls were emitted within one assistant turn.
- User message ID: `8411306729c74d49bcf6b35a89b8aeca`.
- Assistant message ID: `d9ba1a5deb6e4af0853ed7bc0ce90d8c`.
- Scheduler request ID: `2474443638046720`.
- Both native approval cards appeared separately, each with its own controls. The user selected Allow once on both.
- First call, Echo:
  - Native Tool-call ID: `K2fwRMK69bLMKWFuRcbz0HyCwhkPKJyO`.
  - Exact arguments: `{"message":"section-e-multi-01","label":"echo-first"}`.
  - Durable event ID: `7d25308146e04bb9b19ac2cdf1f44428`; action `mock-test-tool/test_tool/echo`; status `completed`.
  - Exact result: `{"message":"section-e-multi-01","label":"echo-first","fixture":"mock-test-tool","note":"This result was generated locally by the harmless test fixture."}`.
- Second call, Controlled Failure:
  - Native Tool-call ID: `PrGSCqCOAM6fJuGJvq5qb77NGCb4gFVr`.
  - Exact arguments: `{"reason":"controlled-test-error"}`.
  - Durable event ID: `e56321d2509e44a29ab02b9ddd191e34`; action `mock-test-tool/test_tool/controlled_failure`; status `failed`.
  - Event error: code `mock_test_failure`, message `Tool action reported failure.`. The Tool-protocol error delivered to the model used the same code and message `Tool action failed.`.
- Read-only API inspection confirmed the single assistant message stores four ordered protocol entries: Echo assistant call, matching Echo Tool result, Controlled Failure assistant call, matching failure Tool result. Each Tool result's `tool_call_id` matches its own distinct call ID.
- The two durable Tool-event records share the same conversation and Scheduler request ID, and their arguments/status/results agree with the corresponding protocol pairs. The failure event has no result payload; the Echo event has no error. No cross-linking or duplicate event was observed.
- The assistant final answer accurately distinguished the successful Echo result from the Controlled Failure error, including the error code. This corrected the inaccurate final reporting observed in the original Qwen Instruct Phase 6 run.
- **Phase 6 Qwen3-VL rerun: PASS.** Two native calls in one logical turn, separate approvals, expected execution outcomes, correct correlation, same-turn completion, and accurate final reporting all verified.

### Updated Section E disposition

- Stronger-model Phase 5 rerun: **PASS**.
- Stronger-model Phase 6 rerun: **PASS**.
- The original Qwen Instruct Phase 5/6 failures remain historical evidence and are not erased; the Qwen3-VL reruns demonstrate that both scenarios pass with the stronger model.
- No application code change was indicated by these reruns. Persisted Tool-call/result correlation behaved correctly in both scenarios.
- The live-model native Worker-to-Toolbox-to-Worker acceptance campaign is **COMPLETE**. The user confirmed that the Echo Tool exercise covered the full path; the simplicity of the Echo action does not reduce the end-to-end coverage. A separate deterministic automated integration test may be added later as optional regression coverage, but it is not an acceptance prerequisite.

## Post-campaign issue disposition and follow-up scope

- **E-005 false Sleep warning: RESOLVED.** The subsequent CPU-only lifecycle changes also removed the warning in the user's runtime. It is no longer an outstanding issue.
- **E-002 Qwen Coder Tool-call behavior: NOT TREATED AS AN APPLICATION DEFECT.** The user suspects model-side reliability/hallucination. Other tested models, including Qwen Instruct and heavier models, produced working native Tool calls. Keep this as a model-specific compatibility observation unless new evidence demonstrates an application defect; do not block P6 close-out on it.
- **E-006 runtime-selected chat-template identity: OPEN EVIDENCE GAP.** The exact runtime-selected template identity was not captured. This is not a demonstrated Tool-dispatch failure.
- **Live native Tool-call path: ACCEPTED.** The real-model Echo Tool test exercised the complete path, including native call generation, dispatch, approval/denial, execution, result delivery to the same Worker turn, model continuation, persisted history/correlation, and cleanup. No duplicate live test is required merely because the fixture action is simple.
- **Automated integrated mock regression test: OPTIONAL FOLLOW-UP.** It is distinct from live-model acceptance and is not required to close the campaign.
- **Toolbox product improvements:** tracked in the Post-acceptance Toolbox improvements backlog in the P6 design document. Implement one item at a time, starting with Chat Tool selector toggles.
