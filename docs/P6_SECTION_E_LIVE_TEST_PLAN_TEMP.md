# P6 Section E: Live-model acceptance test plan

**Status:** Planned; not executed.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md` Section E  
**Results record:** `docs/P6_SECTION_E_LIVE_TEST_RESULTS_TEMP.md`  
**Execution environment:** User's WSL machine, using the connected Remote Desktop Commander session when authorized.  
**Purpose:** Run a reproducible, staged live acceptance campaign against the actual Qwen models and the running betterVRAMd application. This file is the stable test plan. Actual observations, logs, failures, and conclusions belong only in the separate results record.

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

## Phase 2. Real-model Tool-call selection and native formatting

**Goal:** Separate the two observed model problems:
- Qwen Instruct often does not choose to call the Tool unless the request is explicit.
- Qwen Coder may print JSON as ordinary assistant text instead of emitting a structured native Tool call.

Test one model at a time, using the same fixture, same conversation conditions, and equivalent prompts. Record each attempt independently. Do not combine the two model results.

### Preparation

In WebUI, select the exact Qwen Instruct registry entry identified in Phase 0, load/wake it, and verify the UI reports it awake. Repeat later with the exact Qwen Coder entry. Do not change model templates or generation settings during this phase.

### Prompt A: natural request

Use this exact prompt for each model:

```text
I need you to echo the value section-e-natural-01 using the available Echo test input tool. Return the tool result in your answer.
```

Record whether the model:
- Emits a structured native Tool call.
- Replies with ordinary text and no Tool call.
- Prints JSON as ordinary text.
- Produces some other output.

### Prompt B: explicit instruction

Use this exact prompt for each model:

```text
Use the tool provided and echo a random message. You must call the available Echo test input tool, not answer in text. Set its message argument to "section-e-explicit-01". After the tool returns, tell me the exact message it echoed.
```

This retains the user's previously reported successful instruction pattern ("use the tool provided and echo a random message") while making the selected Echo action and expected argument unambiguous. If this still does not produce a native Tool call, record the full trace and stop rather than interpreting JSON-looking assistant text as a call.

Record the same distinctions. If the model emits a native Tool call, complete the approval action and record whether it receives the result and answers.

### Prompt C: structured-call control

Use this exact prompt for each model:

```text
Use the available Return a controlled test failure tool now. Do not simulate the call in text. After the tool returns its failure result, explain that result.
```

This checks whether the model can request the second registered action using the native Tool-call channel. It also provides the input for Phase 4; record the failure result here without assuming continuation passed.

### Evidence commands

After each attempt, capture current request and queue state:

```bash
curl -sS 'http://127.0.0.1:8765/v1/requests?limit=20&offset=0' | .venv/bin/python -m json.tool
curl -sS http://127.0.0.1:8765/v1/queue | .venv/bin/python -m json.tool
curl -sS http://127.0.0.1:8765/v1/status | .venv/bin/python -m json.tool
```

Capture the correlated trace from the live terminal. Search for `[CHAT_TRACE request=... turn=...]` and retain all stages for the same request. The key boundary markers are `tool_catalog`, `manager_to_worker`, `backend_to_llama_ipc`, `llama_ipc_received`, `llama_generation_input`, `llama_http_request`, `llama_rendered_prompt`, `llama_round_complete`, `llama_structured_tool_call`, `llama_ipc_event`, `api_received_tool_call`, `api_to_worker_tool_result`, and `worker_final`.

Capture the current log tail using the exact log path identified in Phase 0:

```bash
tail -n 250 /path/to/identified/application-or-worker-log
```

### Expected outcome

- Both models can emit structured native Tool calls when the request and Tool definitions are understood by the model.
- A native Tool call is visible as a Tool activity/approval card and has structured name/arguments in the event path.
- Ordinary JSON in assistant content is correctly distinguished from a native Tool call and is not executed.
- Differences between natural and explicit prompting are measured rather than hidden.
- If Coder prints JSON instead of a native call, preserve the raw output and relevant Worker logs. This is a failure to diagnose, not a pass.

### Stop conditions

If neither model produces a native Tool call with Prompt B, stop this phase and preserve raw output/logs for a chat-template/protocol investigation. Do not proceed to approval-continuation acceptance until at least one real model can produce a structured call reliably.

---

## Phase 3. Real-model Allow and same-turn continuation

**Goal:** Verify the complete approval path using one real model that passed Phase 2's native-call test.

### WebUI scenario

Use the explicit Echo prompt from Phase 2 Prompt B with a new unique value:

```text
Call the available Echo test input tool now. Set its message argument to "section-e-allow-01". Do not write JSON in your answer. After receiving the tool result, explain what it returned.
```

When the approval card appears:
1. Record the Worker state and visible Tool activity before deciding.
2. Choose **Allow once**.
3. Observe the Tool execution and result.
4. Observe whether the same model resumes and generates its final answer.
5. Record whether the Worker remained awake during the approval wait and continuation.

### Evidence commands

During the approval wait, and again after the final answer:

```bash
curl -sS http://127.0.0.1:8765/v1/status | .venv/bin/python -m json.tool
curl -sS http://127.0.0.1:8765/v1/queue | .venv/bin/python -m json.tool
curl -sS 'http://127.0.0.1:8765/v1/requests?limit=20&offset=0' | .venv/bin/python -m json.tool
```

Capture application/Worker log tails using the paths found in Phase 0.

### Expected outcome

- The approval card appears for the structured Tool call.
- Worker remains active/awake while approval is pending.
- Allow executes the fixture action exactly once.
- Tool result is delivered to the same Worker-owned logical turn.
- The same model resumes inference and produces one final assistant answer.
- The request is terminal only after the final answer; no premature incomplete/no-final-answer result appears.
- The final answer accurately reflects the fixture result.

### Stop conditions

Stop if the approval card is missing, Worker sleeps/stops during approval, the action is duplicated, the result is not returned to the model, or the request becomes terminal before continuation. Preserve the complete event/log sequence.

---

## Phase 4. Real-model Deny and Tool-failure continuation

**Goal:** Verify that denial and Tool execution failure are returned to the same model turn as outcomes, not treated as application-turn completion.

### Scenario A: Deny

Use a fresh unique value:

```text
Call the available Echo test input tool now. Set its message argument to "section-e-deny-01". Do not write JSON in your answer. After receiving the tool outcome, explain what happened.
```

When the approval card appears, choose **Deny**. Observe whether the denial result is returned to the model and whether it produces a final answer.

### Scenario B: Tool failure

Use:

```text
Call the available Return a controlled test failure tool now. Do not simulate the call in text. After receiving the tool outcome, explain what happened.
```

Choose **Allow once** if the fixture presents the normal approval card. The fixture action should return its controlled failure outcome. Observe whether the model continues and produces a final answer.

### Evidence commands

After each scenario:

```bash
curl -sS 'http://127.0.0.1:8765/v1/requests?limit=20&offset=0' | .venv/bin/python -m json.tool
curl -sS http://127.0.0.1:8765/v1/queue | .venv/bin/python -m json.tool
curl -sS http://127.0.0.1:8765/v1/status | .venv/bin/python -m json.tool
```

Capture application/Worker log tails using the Phase 0 log paths.

### Expected outcome

- Deny produces a denial Tool result delivered to the same Worker turn.
- The Worker remains active while the denial is processed.
- The model resumes and produces one final answer that reflects the denial.
- The controlled fixture failure is recorded as a failed Tool outcome.
- The failure outcome is delivered to the same Worker turn.
- The model resumes and produces one final answer that explains the failure.
- Neither outcome causes premature turn completion or a duplicate assistant message.

---

## Phase 5. Multiple Tool calls in one logical model turn

**Goal:** Verify ordered batches or sequential Tool calls and their result correlation within one logical Worker turn.

### WebUI scenario

Use a prompt that requests both harmless fixture actions:

```text
In this turn, use both available tools: first call Echo test input with message "section-e-multi-01", then call Return a controlled test failure. Do not simulate either call in text. Wait for the actual result of each tool before giving your final summary.
```

Complete each approval card as it appears. Record the order in which the model requested the Tools, the order in which they executed, and the result returned for each.

### Evidence commands

```bash
curl -sS 'http://127.0.0.1:8765/v1/requests?limit=20&offset=0' | .venv/bin/python -m json.tool
curl -sS http://127.0.0.1:8765/v1/queue | .venv/bin/python -m json.tool
```

Capture application/Worker logs for the complete turn.

### Expected outcome

- Both Tool calls are represented as structured native calls, not text JSON.
- Each Tool call has distinct correlation identifiers and a distinct durable event.
- Each result is delivered to the correct Tool call and same logical model turn.
- The model continues after the outcomes and produces one final assistant answer.
- No Tool result is lost, crossed, duplicated, or mistaken for final completion.

### Stop conditions

Stop if the model emits only one call, emits JSON text, or the application loses correlation. Record exactly what happened; do not repeatedly prompt until a desired outcome appears.

---

## Phase 6. Queue continuation and Sleep ordering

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

```bash
curl -sS -X POST http://127.0.0.1:8765/v1/requests \
  -H 'Content-Type: application/json' \
  -d '{"model":"YOUR_EXACT_MODEL_REGISTRY_NAME","prompt":"section-e-queue-01: Reply with this exact identifier."}'
curl -sS -X POST http://127.0.0.1:8765/v1/requests \
  -H 'Content-Type: application/json' \
  -d '{"model":"YOUR_EXACT_MODEL_REGISTRY_NAME","prompt":"section-e-queue-02: Reply with this exact identifier."}'
```

Record returned request IDs. Poll queue and request history while the requests are running:

```bash
curl -sS http://127.0.0.1:8765/v1/queue | .venv/bin/python -m json.tool
curl -sS 'http://127.0.0.1:8765/v1/requests?limit=20&offset=0' | .venv/bin/python -m json.tool
curl -sS http://127.0.0.1:8765/v1/status | .venv/bin/python -m json.tool
```

Expected:
- The second request is processed after the first logical turn.
- Worker does not Sleep between same-model requests when the queue policy says it should continue awake.
- After the final request and empty queue, Worker Sleeps.
- Each request has its own final answer and no duplicated or missing assistant output.

### Stop conditions

Do not submit queue tests while another request or approval is active. If the API queue is disabled or the environment cannot safely accept two requests, record that fact and defer this scenario rather than changing queue configuration mid-campaign.

---

## Phase 7. WebUI and CLI Worker-turn parity

**Goal:** Verify that both application entry points submit inference through the same Manager/Scheduler/Worker-owned turn lifecycle. This phase checks ordinary text turns; approval UI remains a WebUI-specific interaction unless the CLI exposes an equivalent approval surface.

### Commands

First inspect the current CLI entry point and help, without starting inference:

```bash
cd ~/projects/betterVRAMd
.venv/bin/python -m vramd --help
```

Use the documented command shown by that help output to submit one ordinary text prompt to the same registered model. Record the exact command actually used in the results file before execution.

After the CLI turn, capture:

```bash
curl -sS http://127.0.0.1:8765/v1/status | .venv/bin/python -m json.tool
curl -sS http://127.0.0.1:8765/v1/queue | .venv/bin/python -m json.tool
```

Compare with an equivalent WebUI ordinary text turn using the same model and equivalent prompt.

### Expected outcome

- Both CLI and WebUI enter the Manager/Scheduler dispatch path.
- The same model-owning Worker performs the inference turn.
- Each client renders its own output, but neither client owns the iterative model-turn lifecycle.
- Successful completion and post-turn Sleep follow the same Scheduler decision.

### Stop conditions

If CLI help does not expose a supported inference command, record the actual CLI entry point from repository documentation/source before attempting inference. Do not invent a CLI invocation.

---

## Phase 8. Restore/reload and historical Tool activity

**Goal:** Confirm that the completed live Tool events remain correctly associated with the conversation after a browser reload.

### WebUI actions

1. Reload the dedicated test conversation.
2. Confirm the final assistant answer is present once.
3. Confirm historical Tool activities show their correct terminal status and result/denial/failure.
4. Confirm historical approval controls are not presented as live pending approvals.
5. Confirm the live request/Worker is not restarted by simply restoring the conversation.

### Commands

```bash
curl -sS 'http://127.0.0.1:8765/v1/conversations?limit=50' | .venv/bin/python -m json.tool
curl -sS http://127.0.0.1:8765/v1/status | .venv/bin/python -m json.tool
```

### Expected outcome

- Conversation history retains one final assistant message per completed turn.
- Tool events remain associated with their originating request and assistant turn.
- Terminal events are display-only after reload.
- No duplicate Tool execution occurs on history restoration.

---

## Phase 9. Final cleanup and acceptance review

**Goal:** Leave the environment in a known state without discarding evidence.

### Commands

First capture final state and logs:

```bash
cd ~/projects/betterVRAMd
curl -sS http://127.0.0.1:8765/v1/status | .venv/bin/python -m json.tool
curl -sS http://127.0.0.1:8765/v1/queue | .venv/bin/python -m json.tool
curl -sS http://127.0.0.1:8765/v1/plugins | .venv/bin/python -m json.tool
```

After the results file contains the complete evidence, stop the fixture:

```bash
curl -sS -X POST http://127.0.0.1:8765/v1/plugins/mock-test-tool/stop
```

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
| Normal text streams final answer then Sleeps with empty queue | 6A |
| Tool call → Allow → result → same model continues → final answer | 3 |
| Tool call → Not Allow → denial result → same model continues | 4A |
| Tool execution failure → failure result → same model continues | 4B |
| Multiple Tool calls in one model turn | 5 |
| Worker remains active during approval wait | 3 and 4A |
| No duplicate assistant messages or premature no-final-answer result | 3–5 and 8 |
| Queued message runs without unnecessary Sleep | 6B |
| Sleep occurs after final answer, not before | 6A |
| WebUI and CLI use same Worker-owned turn lifecycle | 7 |
| Targeted automated tests cover Worker/Toolbox/Scheduler/API boundaries | Existing automated coverage, reviewed separately; not a substitute for live tests |
| Real-model end-to-end acceptance | Phases 2–8 |

**Important:** Section E in the architecture addendum remains unchecked until the relevant real-model scenarios have actually passed. This plan does not mark any acceptance criterion complete.
