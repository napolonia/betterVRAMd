# P6 Section E: Live-model acceptance test plan

**Status:** Live campaign Phases 0–10 complete. The real-model native Worker Tool path passed the end-to-end live scenarios, including Qwen3-VL Phase 5 and 6 reruns with persisted-protocol verification. Model-specific compatibility and response-quality caveats remain documented. A deterministic automated mock integration test is a separate coverage improvement, not a prerequisite for the completed live-model campaign.
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md` Section E  
**Results record:** `docs/P6_SECTION_E_LIVE_TEST_RESULTS_TEMP.md`  
**Execution environment:** User's WSL machine, using the connected Remote Desktop Commander session when authorized.  
**Purpose:** Run a reproducible, staged live acceptance campaign against the actual Qwen models and the running betterVRAMd application. This file is the stable test plan. Actual observations, logs, failures, and conclusions belong only in the separate results record.

## Execution requirements for the remaining phases

If the API process is restarted, its runtime-session configuration resets to the configured default. Reapply gpu_offload=off and verify it again before the next model load.

These requirements apply to every remaining live-test phase unless the user explicitly changes them:

1. **CPU-only model loading and inference:** Before any model load, apply a session-only runtime configuration update using PATCH /v1/config with {"gpu_offload":"off"}. Verify GET /v1/config reports gpu_offload=off. Do not use Save override and do not edit TOML. This session-only setting is required across Worker replacements/wake; a one-time per-load gpu="off" argument is not sufficient because a later Worker replacement may use the global config again. Load test models without a positive GPU-layer override. The effective Worker arguments must show --n-gpu-layers 0 on every start, including after a wake/restart. Verify actual Worker arguments after each load/wake and capture GPU memory before/after. If the runtime cannot enforce or confirm CPU-only operation, stop before inference rather than proceeding with a GPU-backed load.
2. **Chrome Headless location:** Use the Chrome binary found and verified through the authorized Commander WSL environment:
   /home/hramos/.cache/puppeteer/chrome/linux-158.0.8127.91/chrome-linux64/chrome
   Verify that this exact path still exists before browser phases. Launch it headlessly and use its localhost Chrome DevTools Protocol endpoint for WebUI inspection/interactions. If the path is absent, do not silently substitute another browser; record the issue and ask before changing the browser setup.

## Rules for this campaign

1. Execute phases in order. A later phase may depend on an earlier one passing.
2. Run one scenario at a time. Preserve the exact prompt, selected model, model settings, conversation ID, request/turn IDs, and relevant log excerpt.
3. Record every exact prompt and attempt. Qwen Instruct is known to need unusually explicit wording; use the known-good instruction pattern in Prompt B rather than treating a generic request as a valid capability test.
4. Do not parse ordinary assistant text containing JSON as a native Tool call. A native call must arrive through the structured Worker/tool-call event path.
5. Do not change chat templates, model files, inference settings, plugin code, or runtime behavior during baseline observation. If a change becomes necessary, stop, record the evidence, and make that a separately reviewed implementation task.
6. Do not add timeouts, limits, security changes, or workarounds as part of acceptance testing.
7. Do not run destructive cleanup until the relevant evidence has been saved. The mock fixture may be stopped/uninstalled only in the final cleanup phase.
8. Do not claim a pass based on source inspection or a mock/Demo model. Only observed real-model behavior passes a live-model scenario.
9. Keep each phase bounded. After completing a phase, save its result and stop. Resume at the next incomplete phase in a later session if necessary.
10. If the application, Worker, GPU, or model enters an uncertain/unhealthy state, stop the current phase and preserve logs. Do not repeatedly retry a failing CUDA/Worker operation.

## Acceptance evidence standard

For each scenario capture:
- Exact model registry name and GGUF path; projector path if applicable.
- Model chat-template metadata/capabilities as reported by betterVRAMd.
- Relevant inference settings and whether Thinking was enabled.
- Exact user prompt and exact assistant-visible output.
- Whether a structured native Tool call was observed; include Tool name and arguments.
- Approval choice and visible approval-card transitions.
- Request ID, Worker turn ID, Tool-call ID, and durable Tool-event ID when exposed.
- Worker state before, during, and after approval; whether it remained awake.
- Final assistant message count and final response.
- Scheduler queue state and Sleep/Wake observations.
- Relevant application and Worker log excerpts, with timestamps.
- Exact command outputs and any errors.

Use redaction for credentials or unrelated private data. Do not copy secrets into the results file.

---

## Phase 0. Environment and baseline inventory

**Goal:** Establish exactly which checkout, API instance, models, settings, and logs are active before testing. No model is loaded in this phase.

### Commands

Run from the WSL shell:

```bash
cd ~/projects/betterVRAMd
printf '\n=== checkout ===\n'
git branch --show-current
git rev-parse HEAD
git status --short
printf '\n=== runtime versions ===\n'
.venv/bin/python --version
node --version
printf '\n=== API health ===\n'
curl -sS -i http://127.0.0.1:8765/health
printf '\n=== application status ===\n'
curl -sS http://127.0.0.1:8765/v1/status | .venv/bin/python -m json.tool
printf '\n=== registered models ===\n'
curl -sS http://127.0.0.1:8765/v1/models | .venv/bin/python -m json.tool
printf '\n=== active configuration ===\n'
curl -sS http://127.0.0.1:8765/v1/config | .venv/bin/python -m json.tool
printf '\n=== queue ===\n'
curl -sS http://127.0.0.1:8765/v1/queue | .venv/bin/python -m json.tool
printf '\n=== resources ===\n'
curl -sS http://127.0.0.1:8765/v1/resources | .venv/bin/python -m json.tool
printf '\n=== model files ===\n'
find ~/models-tmp -maxdepth 2 -type f \( -name '*.gguf' -o -name '*.GGUF' \) -printf '%p\t%s bytes\n' 2>/dev/null | sort
printf '\n=== GPU query ===\n'
nvidia-smi --query-gpu=name,memory.total,memory.used,memory.free,driver_version --format=csv
printf '\n=== log files ===\n'
find ~/.local/share/vramd/logs -maxdepth 2 -type f -printf '%TY-%Tm-%Td %TH:%TM:%TS %p\n' 2>/dev/null | sort
```

If the API health request fails, do not start a second server blindly. First inspect the running process and configured API state:

```bash
pgrep -af 'vramd.api|python.*vramd'
grep -n -A8 '^\[api\]' config/default.toml
```

If the API is confirmed stopped and API startup is enabled/configured, the documented launch command is:

```bash
cd ~/projects/betterVRAMd
.venv/bin/python -m vramd.api
```

Start it in a dedicated Commander terminal and retain its complete stdout/stderr. Do not launch another instance if one is already listening. With `debug = true` and console logging enabled in the effective local configuration, Python trace messages and llama.cpp verbose output are sent to the terminal. The llama.cpp worker's verbose output is not simultaneously duplicated to `llama-server.log` in this debug+console mode; the application log remains available at `~/.local/share/vramd/logs/vramd.log`.

### Expected outcome

- Correct checkout and branch are identified; working-tree changes are recorded and preserved.
- API health is successful and status/config/model/queue/resource snapshots are captured.
- Exact Qwen Instruct and Qwen Coder registry entries and file paths are identified. Do not infer model identity from a display label alone.
- GPU query provides a baseline, or its failure is recorded without retry loops.
- Current application and Worker log locations are identified.
- No model has been loaded or inference started.

### Stop conditions

Stop if the API is unhealthy, the wrong checkout/branch is active, model files/registry entries cannot be identified, the Worker is already unhealthy, or GPU telemetry indicates the environment is not ready. Record the issue before proceeding.

---

## Phase 1. Mock fixture and Tool availability baseline

**Goal:** Confirm the existing harmless fixture is installed, running, and available in the selected saved conversation. This validates the Toolbox path independently of whether a real model chooses to call it.

### Commands

First inspect the fixture and plugin state:

```bash
cd ~/projects/betterVRAMd
curl -sS http://127.0.0.1:8765/v1/plugins | .venv/bin/python -m json.tool
curl -sS 'http://127.0.0.1:8765/v1/conversations?limit=50' | .venv/bin/python -m json.tool
```

If `mock-test-tool` is not installed, install it once:

```bash
.venv/bin/python scripts/install_mock_test_tool.py
```

Choose or create a dedicated saved WebUI conversation for this campaign. Copy its exact conversation ID from the conversations response, then activate the fixture for that conversation:

```bash
.venv/bin/python scripts/activate_mock_test_tool.py --conversation-id YOUR_CONVERSATION_ID
```

Inspect the API state again:

```bash
curl -sS http://127.0.0.1:8765/v1/plugins | .venv/bin/python -m json.tool
curl -sS http://127.0.0.1:8765/v1/status | .venv/bin/python -m json.tool
```

**Before every model switch and before every model prompt**, verify that `mock-test-tool` is still running and available in the active conversation. Do not rely only on the activation helper's earlier `Runtime: running` message. If the runtime has exited, run the activation command again for the same conversation, then re-check `/v1/plugins`, `/v1/status`, and the conversation's Tool availability. If it exits again, record the time and terminal log, restart it once, and do not submit a model prompt until the fixture is confirmed running. This check is repeated after switching from Instruct to Coder because the fixture has previously exited between model tests.

### WebUI actions

In the dedicated conversation, verify that the Tool is listed as available. Run each fixture action using the application's supported mock-tool test flow:
- Echo test input with a short unique value such as `section-e-echo-01`.
- Return a controlled test failure.

For each action, observe the approval card and choose the appropriate action for that fixture check. Record the result and event IDs.

### Expected outcome

- Fixture runtime starts successfully and reports a running state.
- The component is globally enabled and active in the selected conversation.
- Echo returns the exact supplied test value.
- The controlled-failure action returns a Tool failure outcome that is visible as a failed Tool event.
- Tool activity is correlated with the selected conversation and appears in history after reload.

### Stop conditions

Stop if the fixture cannot start, is not available in the selected conversation, or either fixture action cannot return its expected outcome. Do not change sandbox/runtime configuration to force it to run.

---

## Phase 2. Re-run real-model Tool-call selection and template compatibility

**Goal:** Re-establish the native Tool-call baseline after the recent API streaming-context and conversation Tool-protocol persistence changes. This phase is a fresh baseline, not a continuation of the old Phase 2 results.

### Preparation

- Use a new, dedicated conversation for each model attempt. Do not reuse conversations containing prior failed prompts or assistant replies.
- Confirm the mock-test-tool fixture is running and available in that exact conversation immediately before each attempt.
- Record the exact model registry name, GGUF path, effective inference settings, and model metadata.
- Capture the GGUF chat-template metadata for the selected model and the template actually selected by llama.cpp. Do not infer the template from a model's natural-language answer. If the selected template cannot be established from available metadata/logging, record that gap; do not change it during this baseline.
- Do not change model templates, GGUF files, generation settings, Tool definitions, or application code during this phase.

### Model and prompt sequence

Test Qwen Instruct and Qwen Coder separately. Use a fresh conversation for each prompt attempt, so an unsuccessful assistant response cannot contaminate the next attempt.

**Prompt A: natural request**

\`\`\`text
I need you to echo the value section-e-natural-02 using the available Echo test input tool. Return the tool result in your answer.
\`\`\`

**Prompt B: explicit native-call request**

\`\`\`text
Use the tool provided and echo a random message. You must call the available Echo test input tool, not answer in text. Set its message argument to "section-e-explicit-02". After the tool returns, tell me the exact message it echoed.
\`\`\`

For each attempt, record whether the model emitted a structured native Tool call, ordinary assistant text, JSON/XML-like text, or another result. Never treat formatted text as a native call. If a genuine call is emitted, complete its approval in the WebUI and record the result and final answer.

Do not repeat a failed prompt in the same conversation. A further attempt requires a new clean conversation and must be recorded as a separate attempt.

### Evidence

Capture the request/turn IDs, exact user and assistant messages, Tool catalog, structured messages at Manager→Worker and backend→llama.cpp, selected template metadata, native Tool-call event (if any), and the correlated application/Worker trace. Confirm that the current user message is present at every handoff boundary.

### Expected outcome

- At least one real model emits a genuine structured native Tool call.
- The called Tool name and arguments match the requested Echo action and value.
- The Tool catalog and current user message reach the Worker/backend.
- Plain JSON/XML-like assistant text is not dispatched.
- The actual GGUF template and llama.cpp template selection are known or the missing evidence is explicitly recorded.

### Stop conditions

If neither model emits a native Tool call with Prompt B, stop after recording the evidence. Do not proceed to Phase 3 or later live acceptance. Investigate template selection and native-call formatting as a separate implementation/diagnostic task first.

---

## Phase 3. Real-live WebUI test through Chrome Headless

**Goal:** Verify the real browser-owned WebUI path end to end using Chrome Headless, rather than treating an API-stream diagnostic as a WebUI acceptance test.

### Browser preflight

- Use the Chrome Headless binary and Commander/CDP procedure specified in **Execution requirements for the remaining phases**. Verify the path exists before launch.
- Confirm the browser reports a Headless Chrome version, the betterVRAMd WebUI is loaded from http://127.0.0.1:8765/, and the intended saved conversation is selected.
- Record browser version, page URL, conversation ID, model registry name, and the fixture availability response.
- Submit the prompt through the actual WebUI composer and Send action. Do not substitute a direct API request or script-driven chat endpoint.

### Scenario

Use a model that passed Phase 2. In a clean conversation, submit:

\`\`\`text
Call the available Echo test input tool now. Set its message argument to "section-e-headless-allow-01". Do not write JSON in your answer. After receiving the tool result, explain what it returned.
\`\`\`

When the approval card appears:
1. Confirm the live Tool card is visible and associated with the active assistant attempt.
2. Choose **Allow once** through the WebUI.
3. Observe the Tool result arriving in the same logical turn.
4. Observe the same model resume and produce its final answer.
5. Confirm the Tool card updates to its terminal result without changing chats or reloading the page.
6. Confirm the approval controls are focused/visible when the approval appears.

### Expected outcome

- The request is submitted by the browser-owned WebUI stream.
- A genuine native Tool call appears as a live Tool card.
- The approval card is visible and its controls are brought into view.
- Allow executes the action exactly once.
- The same Worker-owned turn receives the result and resumes.
- The live card displays the terminal result immediately.
- The final assistant answer is correct and appears once.
- Worker Sleep occurs only after the logical turn completes.

### Stop conditions

Stop if the browser cannot be verified as Headless Chrome, the request was not submitted through the WebUI, the native call/approval/result path fails, or the runtime enters an uncertain state. An API-stream success does not substitute for this phase.

---

## Phase 4. Real-model Deny and controlled Tool-failure continuation

**Goal:** Verify that denial and an actual Tool execution failure are returned to the same model turn and do not prematurely finish the assistant turn.

### Scenario A: Deny

In a fresh conversation, submit:

\`\`\`text
Call the available Echo test input tool now. Set its message argument to "section-e-deny-02". Do not write JSON in your answer. After receiving the Tool outcome, explain what happened.
\`\`\`

Choose **Deny** through Chrome Headless WebUI. Record the approval decision, persisted Tool-event status, result/error payload, model continuation, and final answer.

### Scenario B: controlled Tool failure

In another fresh conversation, submit:

\`\`\`text
Call the available Return a controlled test failure tool now. Do not simulate the call in text. After receiving the Tool outcome, explain what happened.
\`\`\`

Choose **Allow once**. Verify from the durable Tool event and fixture result that the action actually returned its configured failure. Do not infer failure merely from a transient UI label. Record whether the failure result is delivered to the same model turn and whether the model produces a final answer explaining it.

### Expected outcome

- Denial is returned as a Tool outcome and the model continues.
- The controlled failure is genuinely produced by the fixture, persisted as a failed Tool event, and returned to the model.
- Both scenarios produce one final assistant answer without premature completion or duplicate messages.
- Approval decisions and terminal event states are visible in the live WebUI and remain correct after reload.

### Stop conditions

Stop if either scenario does not produce a genuine native call, if the persisted event disagrees with the actual execution outcome, or if the Worker does not continue the same logical turn.

---

## Phase 5. Repeated Tool use across separate turns in the same conversation

**Goal:** This is the primary regression test for the current work: verify that a model can call a Tool, finish its answer, receive a new user message in the same conversation, and call a Tool again. In particular, verify that saved native Tool-call/result protocol from the first turn is reconstructed correctly for the second turn.

### Scenario

Use one model that passed Phase 2 and the Chrome Headless WebUI path established in Phase 3. Use one dedicated conversation for both turns. Do not switch conversations or models between the two turns.

**Turn 1**

Submit:

\`\`\`text
Call the available Echo test input tool. Set message to "section-e-repeat-turn-01" and label to "first". You must call the tool now, not describe JSON or XML. After the tool returns, tell me exactly what it returned.
\`\`\`

Approve the call using **Allow once**. Wait for the final assistant answer and terminal Tool result before sending Turn 2.

**Turn 2**

In the same conversation, send this as a new user message:

\`\`\`text
Call the available Echo test input tool again. Set message to "section-e-repeat-turn-02" and label to "second". You must make a new native Tool call now. Do not repeat or describe the previous call. After the tool returns, tell me exactly what it returned.
\`\`\`

Approve the second call using **Allow once**. Wait for the final assistant answer.

### Evidence required for both turns

- Same conversation ID and same model registry entry.
- Distinct request IDs, Worker turn IDs, native Tool-call IDs, and durable Tool-event IDs.
- Exact user prompts, native call names/arguments, approval decisions, Tool results, and final assistant answers.
- After Turn 1, the persisted assistant message contains its native assistant Tool-call plus matching Tool-result protocol.
- Before Turn 2 inference, the reconstructed structured message sequence contains the first user message, first assistant native Tool-call, matching Tool result, first final assistant answer, and second user message, in the correct order.
- The second call uses its own fresh Tool-call ID and requested arguments. No stale ID, duplicated protocol pair, missing result, or cross-linked event.
- The second Tool result is delivered to the second logical turn, and the second final answer appears once.
- The live Tool card for each turn belongs to its own assistant attempt and displays its own terminal result.

### Expected outcome

Both separate user turns in the same saved conversation independently produce a genuine native Tool call, approval, execution, result handoff, model continuation, and one final answer. The second turn must work with the first turn's persisted protocol in its context.

### Stop conditions

If Turn 1 does not complete successfully, do not send Turn 2. If Turn 2 fails, preserve the full database/context and Worker trace. Do not retry in the same conversation or delete its history. This phase is not passed by making two calls in separate conversations or by making two Tool calls within one model turn.

---

## Phase 6. Multiple Tool calls in one logical model turn

**Goal:** Verify ordered multiple Tool calls within one logical Worker turn. This is distinct from Phase 5, which tests separate user turns in the same conversation.

### WebUI scenario

In a fresh conversation, submit:

\`\`\`text
In this turn, use both available tools: first call Echo test input with message "section-e-multi-02", then call Return a controlled test failure. Do not simulate either call in text. Wait for the actual result of each tool before giving your final summary.
\`\`\`

Complete each approval card as it appears. Record the order requested, approved, executed, and returned.

### Expected outcome

- Both calls are genuine structured native calls.
- Each call has distinct correlation identifiers and a distinct durable event.
- Each result is delivered to the correct call and same logical model turn.
- The model continues after both outcomes and produces one final answer.
- No result is lost, crossed, duplicated, or mistaken for final completion.

### Stop conditions

Stop if only one call is emitted, JSON/XML-like text is produced instead of a native call, or correlation/result delivery fails. Do not repeatedly prompt until a desired outcome appears.

---

## Phase 7. Queue continuation and Sleep ordering

**Goal:** Verify Scheduler behaviour around a real model turn, a queued follow-up request, and the final empty-queue Sleep.

### Scenario A: empty queue

1. Ensure the selected real model is awake.
2. Submit one ordinary text message through WebUI.
3. Observe the streamed final answer.
4. Observe Worker state and queue state after completion.

Expected:
- The complete final answer is streamed first.
- Scheduler observes the completed logical turn and empty queue.
- Worker Sleeps only after the final answer and turn completion.
- No Sleep occurs during inference or Tool continuation.

### Scenario B: queued follow-up

Use the API queue only if it is available and the request payload is supported by the current API. Submit two ordinary requests in close succession for the same registered model, using unique prompts. The exact commands are:

\`\`\`bash
curl -sS -X POST http://127.0.0.1:8765/v1/requests \\
  -H 'Content-Type: application/json' \\
  -d '{"model":"YOUR_EXACT_MODEL_REGISTRY_NAME","prompt":"section-e-queue-01: Reply with this exact identifier."}'
curl -sS -X POST http://127.0.0.1:8765/v1/requests \\
  -H 'Content-Type: application/json' \\
  -d '{"model":"YOUR_EXACT_MODEL_REGISTRY_NAME","prompt":"section-e-queue-02: Reply with this exact identifier."}'
\`\`\`

Record returned request IDs. Poll queue and request history while the requests are running:

\`\`\`bash
curl -sS http://127.0.0.1:8765/v1/queue | .venv/bin/python -m json.tool
curl -sS 'http://127.0.0.1:8765/v1/requests?limit=20&offset=0' | .venv/bin/python -m json.tool
curl -sS http://127.0.0.1:8765/v1/status | .venv/bin/python -m json.tool
\`\`\`

Expected:
- The second request is processed after the first logical turn.
- Worker does not Sleep between same-model requests when the queue policy says it should continue awake.
- After the final request and empty queue, Worker Sleeps.
- Each request has its own final answer and no duplicated or missing assistant output.

### Stop conditions

Do not submit queue tests while another request or approval is active. If the API queue is disabled or the environment cannot safely accept two requests, record that fact and defer this scenario rather than changing queue configuration mid-campaign.

---

## Phase 8. WebUI and CLI Worker-turn parity

**Goal:** Verify that both application entry points submit inference through the same Manager/Scheduler/Worker-owned turn lifecycle. This phase checks ordinary text turns; approval UI remains a WebUI-specific interaction unless the CLI exposes an equivalent approval surface.

### Commands

First inspect the current CLI entry point and help, without starting inference:

\`\`\`bash
cd ~/projects/betterVRAMd
.venv/bin/python -m vramd --help
\`\`\`

Use the documented command shown by that help output to submit one ordinary text prompt to the same registered model. Record the exact command actually used in the results file before execution.

After the CLI turn, capture:

\`\`\`bash
curl -sS http://127.0.0.1:8765/v1/status | .venv/bin/python -m json.tool
curl -sS http://127.0.0.1:8765/v1/queue | .venv/bin/python -m json.tool
\`\`\`

### Expected outcome

- Both CLI and WebUI enter the Manager/Scheduler dispatch path.
- The same model-owning Worker performs the inference turn.
- Each client renders its own output, but neither client owns the iterative model-turn lifecycle.
- Successful completion and post-turn Sleep follow the same Scheduler decision.

### Stop conditions

If CLI help does not expose a supported inference command, record the actual CLI entry point from repository documentation/source before attempting inference. Do not invent a CLI invocation.

---

## Phase 9. Restore/reload and historical Tool activity

**Goal:** Confirm that completed live Tool events remain correctly associated with their conversation after a browser reload.

### WebUI actions

1. Reload the dedicated test conversation.
2. Confirm each final assistant answer is present once.
3. Confirm each Tool event is attached to the correct originating assistant attempt and shows its own terminal status/result.
4. Confirm historical approval controls are not presented as live pending approvals.
5. Confirm restoring the conversation does not restart a live request or execute a Tool again.

### Expected outcome

- Conversation history retains one final assistant message per completed turn.
- Tool events remain associated with their originating request, turn, and assistant attempt.
- Terminal events are display-only after reload.
- No duplicate Tool execution occurs on history restoration.

---

## Phase 10. Final cleanup and acceptance review

**Goal:** Leave the environment in a known state without discarding evidence.

### Commands

First capture final state and logs:

\`\`\`bash
cd ~/projects/betterVRAMd
curl -sS http://127.0.0.1:8765/v1/status | .venv/bin/python -m json.tool
curl -sS http://127.0.0.1:8765/v1/queue | .venv/bin/python -m json.tool
curl -sS http://127.0.0.1:8765/v1/plugins | .venv/bin/python -m json.tool
\`\`\`

After the results file contains the complete evidence, stop the fixture:

\`\`\`bash
curl -sS -X POST http://127.0.0.1:8765/v1/plugins/mock-test-tool/stop
\`\`\`

Uninstall only if the user wants the fixture removed after the campaign. Do not uninstall automatically if it was present before the campaign.

### Expected outcome

- No pending approval or running Tool action remains.
- Final request and Worker states are recorded.
- Fixture is stopped if this campaign started it.
- Original plugin installation state is preserved unless removal was explicitly requested.
- All Section E checklist items are classified as passed, failed, blocked, or not run based on observed evidence.

---

## Mapping to architecture Section E

| Architecture Section E criterion | Primary phase |
| --- | --- |
| Normal text final answer then Sleeps with empty queue | 7A |
| Tool call → Allow → result → same model continues → final answer | 3 |
| Tool call → Not Allow → denial result → same model continues | 4A |
| Tool execution failure → failure result → same model continues | 4B |
| Repeated Tool use across separate turns in one conversation | 5 |
| Multiple Tool calls in one logical model turn | 6 |
| Worker remains active during approval wait | 3 and 4A |
| No duplicate assistant messages or premature no-final-answer result | 3–6 and 9 |
| Queued message runs without unnecessary Sleep | 7B |
| Sleep occurs after final answer, not before | 7A |
| WebUI and CLI use same Worker-owned turn lifecycle | 8 |
| Targeted automated tests cover Worker/Toolbox/Scheduler/API boundaries | Existing automated coverage, reviewed separately; not a substitute for live tests |
| Real-model end-to-end acceptance | Phases 2–9 |

**Important:** The live-model behavior criteria in the architecture addendum are checked based on the recorded campaign. The native Worker round trip was exercised with real models through the WebUI, including Echo Tool execution, approval/denial, same-turn continuation, persisted protocol, and repeated/multiple Tool calls. The separate automated boundary-coverage follow-up remains open, but does not invalidate the completed live-model scenarios.
