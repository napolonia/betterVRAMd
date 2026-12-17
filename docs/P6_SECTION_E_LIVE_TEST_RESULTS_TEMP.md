# P6 Section E: Live-model acceptance results

**Status:** In progress. Phase 0 complete; Phase 1 inconclusive; Phase 2 failed its native-call prerequisite. Phases 3–9 blocked by the Phase 2 stop condition.  
**Plan:** `docs/P6_SECTION_E_LIVE_TEST_PLAN_TEMP.md`  
**Branch:** `vmm-sleep-wake`  
**Rule:** This file records observed results only. Do not copy expected outcomes here as if they occurred.

## Campaign environment

- Date/time and timezone: 2026-12-17, approximately 14:08–14:12 UTC.
- betterVRAMd branch and commit: `vmm-sleep-wake`, `9872233aebcae3bc6027378827af9f8d5a383b47`.
- Working-tree state: `config/default.toml` modified before campaign. Existing diff: `debug = true` and `plugins.runtime_enabled = true`. Preserved unchanged.
- llama.cpp branch and commit: Not captured.
- WSL/kernel: Linux WSL environment; kernel version not captured.
- GPU/driver/CUDA: NVIDIA GeForce GTX 1050, 4096 MiB, driver 551.86. Initial baseline: 34 MiB used / 3974 MiB free. CUDA build path from effective config: `/home/hramos/llama.cpp/build-cuda`.
- API URL and process: `http://127.0.0.1:8765`, API process PID 10239. API was initially down. It was started by the exploratory `.venv/bin/python -m vramd.api --help` invocation; the module entry point does not implement a help option and instead started the service. No config file was edited.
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

- Status: INCONCLUSIVE
- Fixture installed before campaign: Yes, `mock-test-tool` v1.0.0.
- Fixture runtime state: Activation helper reported `Runtime: running`; subsequent application logs repeatedly reported `Plugin mock-test-tool exited unexpectedly with code -9; stderr tail: '<empty>'` after start attempts.
- Conversation ID: Per-test conversations were created and the fixture was activated for each. The initial prior conversation `130741ffe47d42799639fd92ef780082` was also used for the initial activation check.
- Echo action result: NOT RUN. No action was manually invoked.
- Controlled failure result: NOT RUN.
- Approval/event observations: No native Tool event was created in Phase 2, so no approval card or approval event was produced.
- History/reload observations: NOT RUN.
- Evidence/log references: `scripts/activate_mock_test_tool.py --help` confirmed its options; source confirmed it starts the fixture and enables the component globally plus per conversation. Application log records the unexpected exit code -9.

### Phase 2. Real-model Tool-call selection and native formatting

**Overall status: FAIL.** Neither model produced a native structured Tool call on the explicit prompt. Per the plan's stop rule, do not proceed to approval/continuation phases until this boundary is understood.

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

- Status: BLOCKED. No native Tool call was produced in Phase 2, so there was no legitimate approval request to allow.
- Model/prompt/approval/Worker/Tool result/final answer/IDs/logs: NOT RUN.

### Phase 4. Real-model Deny and Tool-failure continuation

#### Scenario A: Deny

- Status: BLOCKED. No native Tool call or approval request was produced.
- Model/prompt/approval/denial result/continuation/final answer/IDs/logs: NOT RUN.

#### Scenario B: Controlled Tool failure

- Status: BLOCKED. No native Tool call was produced; the fixture's controlled-failure action was not invoked.
- Model/prompt/approval/failure result/continuation/final answer/IDs/logs: NOT RUN.

### Phase 5. Multiple Tool calls in one logical turn

- Status: BLOCKED. No native Tool call was produced.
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
| E-001 | 2 | Qwen Instruct | Generic response to natural prompt; asks user to supply Tool name/parameters on explicit prompt | Conversations `3e58635126ae4e599e359fac7910a45a`, `c9e26b6146664bb6a49d4908dd465037`; request IDs `3831071572492288`, `3831071572492289` | Tool catalog delivery, prompt construction, model template/backend tool support | Open |
| E-002 | 2 | Qwen Coder | Emits fabricated JSON-like Tool descriptions as ordinary text, not native Tool calls | Conversations `2ab96f81f23d4dbc8d94f9b1ac11d781`, `bb1320d1efda4c2b8467729b92a51213`; request IDs `3831071572492291`, `3831071572492290` | Chat template/native Tool-call formatting and Tool catalog delivery | Open |
| E-003 | 1 | Mock Test Tool | Plugin host reported exit code -9 shortly after a successful start response | Full `strace` showed the HTTP handler thread exiting immediately before Bubblewrap received its configured `PR_SET_PDEATHSIG` signal; libseccomp loaded and initialize RPC succeeded | Bubblewrap creator-thread lifetime was incorrectly tied to one HTTP request | Resolved in code; live persistence and graceful stop passed |

Add new issues in order. Do not collapse distinct symptoms into one issue without evidence.

## Section E acceptance summary

| Criterion | Result | Evidence / phase |
| --- | --- | --- |
| Normal text final answer then empty-queue Sleep | NOT RUN | 6A |
| Allow and same-turn continuation | BLOCKED | 3, prerequisite native call absent |
| Deny and same-turn continuation | BLOCKED | 4A, prerequisite native call absent |
| Tool failure and same-turn continuation | BLOCKED | 4B, prerequisite native call absent |
| Multiple Tool calls in one turn | BLOCKED | 5, prerequisite native call absent |
| Worker stays active during approval | BLOCKED | 3–4A, no approval occurred |
| No duplicate/premature assistant completion | BLOCKED | 3–5, no Tool continuation occurred |
| Queued follow-up without unnecessary Sleep | NOT RUN | 6B |
| Sleep after final answer | NOT RUN | 6A |
| WebUI/CLI Worker-turn parity | NOT RUN | 7 |
| Targeted automated boundary coverage reviewed | NOT RUN | Separate review |
| Complete real-model end-to-end acceptance | BLOCKED | Phase 2 stop condition |

## Handover notes

- Last completed phase: Phase 2 baseline attempts; stop condition reached.
- Next phase: Analysis only. Do not continue into approval/continuation tests until the native-call boundary is understood.
- Current application/model state: API remains running at `127.0.0.1:8765` (PID 10239). Both Qwen Instruct and Qwen Coder workers are retained and report `sleeping`; the status `active_model` field still names Qwen Coder. Queue is empty, with 4 completed and 0 failed requests. GPU reports 123 MiB used / 3885 MiB free. Mock fixture remains installed; its host process reported exit code -9 after starts.
- Any local uncommitted changes: Pre-existing `config/default.toml` modifications remain untouched.
- Exact next action: Inspect the generated Tool catalog definitions, the exact prompt/messages passed to llama.cpp, each model's chat template/metadata and raw structured response. Separately investigate the fixture host exit code -9. Do not change model templates, settings, runtime code or configuration during this evidence review.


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
