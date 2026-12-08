# Desktop Commander Validation Runbook

> Temporary acceptance runbook for branch vmm-sleep-wake. Keep this file until the acceptance campaign is complete. Record results here so a new chat can resume without reconstructing the plan.

## 1. Purpose and rules

This campaign validates implemented priorities against the actual local application, browser, model runtime and CUDA hardware. Automated tests are necessary but do not replace interactive or hardware acceptance.

### Mandatory one-session workflow

**One Commander connection/session is one bounded test block. Do not chain multiple priority sessions together.** The purpose of this limit is to preserve test evidence and avoid exhausting the ChatGPT conversation before results have been written down.

1. Before connecting, choose one objective with a clear scope and stopping point. A session may include the baseline checks strictly needed for that objective, but must not roll into another priority or unrelated test campaign.
2. At the end of that objective, stop testing even if Commander is still connected and time remains. If an unexpected issue blocks the objective, record it and stop or perform only the minimum safe checks needed to characterize that issue.
3. **Immediately update this runbook before starting another Commander session.** Record the date, branch/starting and ending commits, environment, exact commands/actions, PASS/FAIL/BLOCKED/NOT RUN outcomes, test counts, relevant output/logs, deviations, unresolved issues and the next safe step. Preserve failures and partial results; do not wait for a later session to document them.
4. Commit the runbook update to GitHub. Verify that the commit and updated file are present on the project branch.
5. Update `DEVELOPMENT_STATUS.md` and/or `ROADMAP.md` in the same handover when the evidence changes implementation status, priority acceptance, known risks or next steps. Keep claims limited to what was actually tested.
6. Only after the documentation is committed should another test session be planned. A new chat must be able to resume from the runbook without relying on chat history or recollection.

**This workflow is mandatory even when Commander remains available. Protecting and preserving completed test evidence takes priority over running more tests in the same session.** Never combine several priorities into one extended Commander session merely to make progress faster.

- Work from the exact branch and commit recorded in the session log.
- Mark every test group PASS, FAIL, BLOCKED or NOT RUN. Never silently skip a test.
- On failure, capture the action/command, output, relevant logs and smallest reproducible sequence.
- Avoid patching midway through a test block unless the failure blocks further safe testing. Record the failure, finish independent checks, then fix and rerun affected tests.
- Do not claim acceptance solely because source-level/mock tests pass.
- betterVRAMd owns scheduling and worker lifecycle policy. Do not use llama.cpp /internal/sleep as the lifecycle controller.
- Use disposable conversations and documents. Back up persistent state before migration, deletion or failure-injection tests.
- Do not kill processes, corrupt files or inject GPU/runtime failures without confirming the target and cleanup procedure.

## 2. Session baseline

Run from the repository:

~~~bash
cd ~/projects/betterVRAMd
git status --short --branch
git rev-parse HEAD
git log -1 --oneline
git pull --ff-only origin vmm-sleep-wake
git status --short --branch
git rev-parse HEAD
.venv/bin/python --version
node --version
~~~

Record branch, starting and ending commit, clean/dirty working tree, date/time, Desktop Commander device, OS/WSL, Python/Node versions, GPU/driver/CUDA, model GGUF path, matching mmproj path, betterVRAMd state/config location, llama.cpp commit, binary and build directory.

Do not start destructive or live-runtime checks until the working tree, branch, model paths and state directory are understood.

## 3. Automated regression baseline

Run once before browser or hardware acceptance. Save full output and exit codes.

### 3.1 Python

~~~bash
cd ~/projects/betterVRAMd
.venv/bin/python -m compileall -q vramd
.venv/bin/python -m pytest -q
~~~

Expected: all tests pass. Record exact counts and duration. Historical results are not a substitute for this fresh run.

### 3.2 JavaScript

~~~bash
cd ~/projects/betterVRAMd
node --test tests/test_request_history.js tests/test_streaming.js tests/test_markdown_renderer.js
node --test tests/test_chat_context.js tests/test_composer_editor.mjs tests/test_message_actions.js
~~~

Expected: all selected suites pass. If a test requires a different runner, record the error and inspect its runner rather than omitting it.

### 3.3 CLI/config smoke checks

~~~bash
cd ~/projects/betterVRAMd
.venv/bin/python -m vramd --help
.venv/bin/python -m vramd config validate
.venv/bin/python -m vramd model --help
.venv/bin/python -m vramd resource --help
~~~

Expected: clean help output, valid configuration and documented command options. Do not change persistent settings during smoke checks.

## 4. Priority 0 — Chat completion safety and recovery

Prerequisites: betterVRAMd running, compatible local llama.cpp worker binary, registered model and disposable conversation. Template-specific checks require a model whose active template advertises reasoning-budget support.

### P0-A. Actual template capability and budget propagation
1. Record model/GGUF, template metadata, llama.cpp binary and commit.
2. Load the model through betterVRAMd.
3. Inspect diagnostics for reasoning-budget capability.
4. Submit a Thinking request. Record effective reasoning budget, answer reserve, transition reserve, total max-token limit and backend finish reason.
5. Confirm the budget is forwarded only when the active template supports both reasoning boundary markers.
6. If unsupported, confirm safe degradation without malformed request options.

Pass: capability and budget match the actual loaded model/template and worker binary; unsupported templates do not receive unsupported controls.

### P0-B. Thinking-to-final transition
1. Submit a prompt that reliably produces short Thinking and a concise final answer.
2. Confirm Thinking and final answer are separated in UI/API.
3. Confirm final answer is emitted within the overall generation limit.
4. Repeat with an unsupported template if available.

Pass: expected final answer is produced; reasoning-only output is never marked complete.

### P0-C. Context exhaustion and same-conversation recovery
1. In a disposable conversation, submit enough context to trigger explicit context overflow.
2. Confirm a specific context-window error, not a generic inference failure.
3. Submit a smaller prompt in the same conversation.
4. If safely reproducible, test generation ending at its limit after generation starts.
5. Refresh and verify the incomplete turn remains visible and recoverable.

Pass: prompt context overflow and incomplete generation are distinguishable; same-conversation follow-up works; unanswered turns are not fed back as completed context.

### P0-D. Interrupted, cancelled and retry paths
1. Start a streamed response and cancel while tokens are arriving.
2. Verify partial output and terminal state.
3. Retry in the same conversation.
4. Refresh during or immediately after a disposable request and inspect restoration.
5. Test non-streaming/API completion if available.

Pass: partial/blank output is not represented as a successful complete answer; retry and recovery work; request history and persisted turns agree.

Evidence: request diagnostics, API/SSE terminal metadata, transcript before/after refresh and worker logs. Exclude secrets.

## 5. Priority 1 — Persistent conversations and WebUI

Prerequisites: local WebUI/API and disposable conversations/files.

### P1-A. Conversation lifecycle
- Create a conversation and submit at least two turns.
- Create a second conversation; switch rapidly between them.
- Refresh/reopen both; rename one and delete only the disposable second.
- Verify active conversation and transcript after each action.

Pass: no lost, duplicated, cross-contaminated or stale messages; rename/delete affect only the intended conversation.

### P1-B. Edit and Regenerate branching
- Edit an earlier saved user message and submit the replacement.
- Confirm a new branch is created and the source conversation is unchanged.
- Regenerate a saved assistant response; confirm generation settings are restored.
- Refresh with a pending branch prompt; confirm it restores read-only and can be retried.
- Exercise cancel and a reproducible pre-persistence failure if safe.
- Confirm retries do not create duplicate branches/messages.

Pass: source is immutable; ancestry and messages are correct; retry/cancel/reload do not duplicate or lose the pending prompt.

### P1-C. Attachments
- Attach, preview, remove and submit an image.
- Refresh/reopen and verify managed image references restore.
- Attach a Library document and verify its explicit snapshot is retained.
- Test missing/deleted source and over-limit/unsupported files.

Pass: preview, pending queues, persisted references and restored messages remain consistent; no accidental attachment carry-over.

### P1-D. Streaming and composer interaction
- Submit, cancel, retry and switch conversations during active streaming.
- Exercise Edit, Regenerate, New Chat and delete guards while editing a prompt or reading an attachment.
- Confirm pending branch prompt remains read-only and is not reset.
- Confirm SSE completion works when [DONE] arrives before server connection close.

Pass: stale requests cannot overwrite newer conversations; blocked actions preserve in-progress state; stream completion/cancellation is deterministic.

### P1-E. Model controls and shutdown
- Switch registered models and inspect loading/recovery feedback.
- Explicitly load and unload a model.
- Confirm registration alone does not load model weights into VRAM.
- Shut down through the UI and verify managed worker cleanup.
- Confirm lifecycle does not rely on llama.cpp built-in sleep endpoint.

Pass: state is truthful; explicit load/unload works; orderly shutdown cleans managed workers.

### P1-F. Layout and accessibility
- Check desktop and narrow/mobile widths.
- Navigate core workflows by keyboard.
- Check focus visibility, labels, live announcements, dialog focus and readable errors.
- Confirm routine Monitoring polling does not steal focus or repeatedly announce success.

Pass: core workflows remain operable and feedback is perceivable.

## 6. Priority 2 — Monitoring and operational visibility

Prerequisites: active worker and, where possible, a retained sleeping worker.

1. Open Monitoring and record manager, active/default model, worker counts, retention cap, per-worker state and process details.
2. Select a worker/request detail; wait through several automatic refreshes and verify selection/context remains stable.
3. Trigger manual refresh and verify explicit refresh status.
4. Confirm routine successful polling does not repeatedly announce success.
5. If feasible, make telemetry unavailable in a controlled reversible way; verify stale/unavailable differs from zero.
6. Restore telemetry and verify recovery.
7. Inspect request details for Thinking budget, finish reason, token usage, speed and incomplete/empty-answer explanations when present.

Pass: display matches manager/worker reality; stale, unavailable and zero are distinct; polling does not disrupt context.

## 7. Priority 3 — CLI and terminal acceptance

Use a registered test model and reversible config changes.

### P3-A. Help and output modes
~~~bash
cd ~/projects/betterVRAMd
.venv/bin/python -m vramd --help
.venv/bin/python -m vramd model --help
.venv/bin/python -m vramd resource --help
.venv/bin/python -m vramd config --help
~~~
- Check shell help, vramd prefix shorthand and subcommand usage.
- Compare normal, quiet, JSON, redirected and TERM=dumb output.
- Confirm redirected output has no ANSI/control characters.
- Pipe JSON to a parser and confirm strict machine-readable output.

### P3-B. Model selection and lifecycle
- List and inspect registered models.
- Register a disposable model if needed; verify registration does not load it.
- Set/inspect default model and Chat without -m.
- Test unique case-insensitive prefix and ambiguous prefix handling.
- Run model load --estimate and verify it has no load side effect.
- Explicitly load with overrides, inspect status, then unload.
- Confirm explicit load/unload commands and help remain available.

Pass: default model works; estimates are side-effect-free; registration/load/unload semantics are correct.

### P3-C. Resource estimates and configuration
- Run resource estimate for GPU and all other supported resource dimensions.
- Check model-load estimates with and without overrides.
- Inspect grouped config list for readability and correct current/default/persisted values.
- Test persistent config set/reset only on a known reversible setting.
- Validate config and restore the original value.

Pass: estimates expose documented dimensions and assumptions; config is readable; persistent recovery commands work.

### P3-D. Shell, attachments, queue and cancellation
- Exercise completion, model path completion, history save/reload and file permissions.
- Test /file PATH and /image PATH with disposable files; verify /clear clears pending attachments and context.
- Inspect queue list/details/cancel with a disposable request.
- Interrupt a command and interactive shell with Ctrl-C; verify exit code 130.
- Check piping, redirection and non-TTY behaviour.

Pass: shell is predictable; history is private; cancellation status is correct; output is clean; attachments and queue commands work.

## 8. Priority 4 — Multimodal resource accounting and recovery

Prerequisites: compatible multimodal model and matching mmproj, GPU monitoring, confirmed test paths and disposable worker. Only inject failures after reviewing the exact mechanism and cleanup plan.

1. Capture device-wide VRAM before model load, after main model load, after projector load, before/after SLEEP and before/after WAKE.
2. Run image inference after fresh load.
3. Run repeated manager-controlled SLEEP/WAKE and repeat image inference after each wake.
4. Reproduce projector/MTMD reconstruction failure only if a safe deterministic test hook exists.
5. Verify quarantine, process cleanup, mapping/allocation ownership and successful replacement load.
6. Verify fail-closed behaviour if cleanup cannot be confirmed.
7. Compare VRAM snapshots, logs and process state.

Pass: projector reconstruction works or failure is contained; stale ownership/mappings are not reused; diagnostics explain resource changes.

Do not infer projector memory behaviour from main-model VMM tests. MMProj/MTMD is reconstructed from its configured file on WAKE.

## 9. Priority 5 — Optional CUDA temporary-pool runtime validation

Prerequisites: correct custom llama.cpp CUDA build, known flags, compatible GPU and repeatable model.

1. Confirm tested binary/library is the intended GGML_CUDA_NO_POOL_VMM build, not GGML_CUDA_NO_VMM.
2. Record CMake cache options, compiler, CUDA toolkit, GPU and driver.
3. Capture baseline VRAM and run an ordinary temporary-allocation workload.
4. Observe whether ordinary temporary allocations use the legacy CUDA pool.
5. Load through betterVRAMd, perform manager-controlled SLEEP/WAKE and verify model-weight VMM still releases/restores.
6. Repeat to detect leaks/cumulative VRAM growth.
7. Compare with normal VMM build only if both builds are available and comparison is controlled.

Pass: temporary allocations use intended legacy pool while model-weight SLEEP/WAKE still uses VMM; no unexplained cumulative VRAM growth.

GGML_CUDA_NO_POOL_VMM is not equivalent to disabling all VMM with GGML_CUDA_NO_VMM.

## 10. Priority 6 — Tools/Plugins design gate

This is not a runtime test yet. No executable plugin or external service connection is authorized by current scope.

Record explicit decisions for:
- Integration types: built-in adapters, user-supplied HTTP/API, MCP-compatible servers, or staged combination.
- Manifest: stable identity, version, compatibility, provenance, integrity, capabilities and permissions.
- Separate discovery, registration, installation, enablement, disablement and removal semantics.
- Credential storage, redaction, rotation and access boundaries.
- User approval and per-tool/action permission model.
- Execution isolation, audit, timeout/cancellation, resource admission and worker lifecycle.
- Whether/how model-initiated tool calls may ever be enabled.

Exit criterion: written, user-approved architecture and threat model. Do not implement execution until this gate is explicitly approved.

## 11. Priority 7 — Library document capabilities

Prerequisites: disposable TXT, Markdown and PDF files, including scanned/image-only PDF and files near size/page/text limits.

1. Add TXT and Markdown to Library; inspect metadata and extracted content.
2. Add a text PDF and verify extraction/page handling.
3. Add scanned/image-only PDF and verify clear unsupported/OCR feedback.
4. Exercise source-size, page-count, extracted-text and attachment-count limits.
5. Explicitly attach a Library document to a disposable conversation and verify it is included only for that attachment.
6. Refresh/reopen and verify durable attachment snapshot.
7. Delete original Library source and verify conversation snapshot retention.
8. Test missing/corrupt source and optional pypdf absence if safely reproducible.
9. Confirm no automatic/background Library retrieval injects prompt content.

Pass: limits and failure feedback are clear; explicit snapshots restore; deleting source does not silently corrupt saved snapshot; no implicit prompt injection occurs.

## 12. Results log

Append a dated entry after each test block. Keep concise summaries here and detailed logs/screenshots in a separate local evidence directory.

### Session 1 — Baseline
- Date/time: 2026-12-08, Commander/WSL session
- Branch / commit: `vmm-sleep-wake`; started at `7d6f8d8`. A local modification to `config/default.toml` was preserved throughout.
- Python suite: **882 passed** after the reasoning-capability registry fix; this run predates the later measured-admission patch.
- Node suites: **43 passed** across the request-history/streaming/Markdown and chat-context/composer/message-action suites.
- Compileall: PASS (`.venv/bin/python -m compileall -q vramd`).
- CLI/config smoke: PASS for root/model/resource help and `config validate`.
- Result: PARTIAL
- Notes / evidence: WSL Python 3.14.4, Node 22.22.1, GTX 1050 4 GiB; custom llama.cpp checkout `ec3cab9ef`, CUDA 12.6 `build-cuda`. The branch has since advanced to `28db75453641a48d92ea0fb6b33c4d535395b7ae`; rerun the full suites after pulling the measured-admission changes.

### Session 2 — Priorities 1, 2 and 7 (API acceptance; browser blocked)
- Date/time / branch / commit: 2026-12-08; `vmm-sleep-wake`, latest code at `28db75453641a48d92ea0fb6b33c4d535395b7ae`.
- P1-A: API conversation create/read/rename/delete PASS. Disposable records were deleted.
- P1-B: API Edit and Regenerate branch creation PASS. Identical operation retry returned the same branch; reusing the operation ID with changed content returned HTTP 409; source conversation remained unchanged. Disposable branches were deleted.
- P1-C: API image attachment upload/read/delete PASS using a disposable PNG. Browser preview, reload restoration and actual multimodal attachment UI remain untested.
- P1-D: Streaming disconnect was acknowledged as cancellation; a partial response was retained and a same-conversation follow-up succeeded. Browser retry/cancel UI remains untested.
- P1-E: Explicit API model load/unload and retained-worker SLEEP were exercised. Interactive CLI default-model chat was also tested. Full same-manager UI model-switch/recovery flow remains untested.
- P1-F: BLOCKED. No Chromium/Chrome/Edge or Playwright/Puppeteer runtime was available to Commander; no browser interaction/accessibility run was possible.
- P2: API status/resource polling returned stable state and did not alter conversations. Dashboard polling, stale telemetry and recovery UI remain untested.
- P7: TXT Library upload/metadata/content/delete PASS. PDF upload PASS; extraction returned clear optional-dependency-unavailable feedback because `pypdf` is not installed. Text PDF extraction, scanned-PDF feedback, size/page limits, durable snapshots and no-implicit-retrieval browser checks remain BLOCKED/NOT RUN.
- Result: PARTIAL
- Failures / fixes / evidence: Browser acceptance requires a browser runtime. PDF extraction requires the optional `pypdf` dependency. Disposable API test data was cleaned up.

### Session 3 — Priority 3 (CLI)
- Date/time / branch / commit: 2026-12-08; `vmm-sleep-wake`, latest code at `28db75453641a48d92ea0fb6b33c4d535395b7ae`.
- P3-A: Root/model/resource help, config validation, readable `config list`, JSON model/resource estimates PASS. Estimate commands exposed RAM, VRAM, KV, recurrent state, compute-buffer and projector details; no model was loaded by estimate-only commands.
- P3-B: Piped interactive `chat` without `-m` selected the configured default Qwen2.5-Coder model and produced the requested exact response. PASS.
- P3-C: `model load --estimate`, `resource estimate`, model load/unload help and API explicit load/unload PASS. CLI interactive explicit load then unload in one shell remains NOT RUN.
- P3-D: Piped chat/EOF was exercised. Shell completion/history permissions, /file and /image commands, queue command UX, Ctrl-C exit 130, and redirection matrix remain NOT RUN.
- Result: PARTIAL
- Failures / fixes / evidence: `config/default.toml` local modification was not overwritten.

### Session 4 — Priorities 0, 4 and 5 (live model / GPU)
- Date/time / branch / commit: 2026-12-08; `vmm-sleep-wake`; current measured-admission implementation ends at `28db75453641a48d92ea0fb6b33c4d535395b7ae`.
- Model / mmproj: `Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf` plus `mmproj-Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-BF16.gguf`.
- llama.cpp commit / binary / build flags: checkout `ec3cab9ef`; `build-cuda/bin/llama-server`; CUDA 12.6, GTX 1050 4 GiB. Full CMake cache/build flags were not re-captured in this session.
- P0-A: Actual worker advertised reasoning-channel, thinking-toggle and reasoning-budget support. Initial registry refresh failed because only two capability keys were accepted; the registry was fixed to persist all three and migrate older two-key entries with budget support false.
- P0-B: Thinking ON completed with a correct final answer; reasoning budget was 256 tokens and completion usage was 262 tokens including final output. Thinking OFF produced a final-only response without a reasoning channel. PASS for these cases.
- P0-C: A 5,000-word prompt exceeded the 2,048-token context and returned a clear HTTP 400 error. A smaller follow-up in the same conversation then succeeded. PASS.
- P0-D: Client disconnect during SSE was acknowledged as cancellation; request history retained a 16-character partial response and a same-conversation retry succeeded. PASS for this path.
- P4: Fresh projector load and two image inferences (including SLEEP→WAKE reconstruction) succeeded. Logs showed MTMD release before main-model VMM unmap. Observed VRAM: approximately 0 MiB free at peak MTMD initialization, 594 MiB free after projector release, and 3,362 MiB free after main-model VMM unmap. Worker remained tracked and sleeping.
- P4 admission defect: the primary estimator reported a full-GPU projector placement feasible, while llama.cpp's no-allocation estimate was about 4,059 MiB against about 3,445 MiB allocatable. Runtime MTMD initialization consumed the remaining VRAM. A follow-up fix now incorporates llama.cpp's measured context/compute/projector footprint into admission, caches measurements and rechecks retained placements on WAKE. **This fix has not yet been tested.** The deterministic MTMD reconstruction-failure/quarantine path was not injected.
- P5: NOT RUN. The intended `GGML_CUDA_NO_POOL_VMM` build was not verified in this session.
- Result: PARTIAL; P4 admission remains BLOCKED pending retest.
- Failures / fixes / evidence: Reasoning-capability registry fix; measured-admission commits `28183bf`, `5b721d9`, `4c60d5e`, `dbbd0c0`, `5938d1f`, `bb86bb2`, `8c0ca0c`, `28db754`. Commander stopped returning command results during the final graceful API shutdown attempt; no force-kill was issued. Last confirmed state was the Qwen3.5 worker asleep with approximately 3.36 GiB VRAM free.

### P4 implementation review after Session 4 (not a Commander validation session)

- Branch: `vmm-sleep-wake`; implementation changes followed the documented Session 4 baseline.
- Reviewed `vramd/core/lifecycle.py`, `vramd/models/llama_estimator.py`, `vramd/core/manager.py`, `vramd/inference/llama_cpp.py`, and the estimator/admission regression coverage.
- Findings and corrections:
  - Automatic placement retries use `dataclasses.replace` on the resource budget; the original budget is not mutated. Successful admission reports the original allocatable RAM/VRAM values. Added a regression test.
  - Relative helper fallback is now anchored to `project_root`; absent helper/server configuration returns unavailable instead of using `Path(".")`.
  - `llama-fit-params` now receives `--device CUDA{device_index}`; the index was already part of the estimate cache key.
  - Effective thread count now reaches manager estimate, measured admission, fresh load/reload, and retained-worker WAKE revalidation. Explicit model-load thread changes trigger worker replacement instead of conflicting with retained settings.
  - `ModelMemoryEstimate.llama_cpp` remains the final optional dataclass field; positional compatibility is covered.
  - WAKE revalidates the exact retained GPU-layer count with the retained worker's context, parallel-slot and thread settings before sending WAKE.
- Commits: `d812fd3`, `ca0ddd5`, `fcf4aa9`, `7365567`, `2669560`, `aad0bf8`, `29304de`, `3fd34d4`, `59685db`.
- Tests added/updated: `tests/test_llama_estimator.py`, `tests/test_measured_memory_admission.py`.
- Result: IMPLEMENTATION REVIEW COMPLETE; **tests NOT RUN**. No Commander session, compile, full-suite, live model or GPU validation was performed.
- Next step: one bounded P4-only Commander session. Run focused admission/helper tests and compile checks first; stop and document immediately after that objective. Do not proceed to P5 or unrelated acceptance.

### Session 5 — P4 focused admission regression checkpoint

- Date: 2026-12-08.
- Branch: `vmm-sleep-wake`; user pulled through documentation commit `3cf94a7c5b75f0c6a5b254a0c1041bad84e758b9`.
- Commands:
  - `.venv/bin/python -m pytest -q tests/test_llama_estimator.py tests/test_measured_memory_admission.py`
  - `.venv/bin/python -m compileall -q vramd`
- Result: **18 passed, 1 failed** in 2.38s; compileall completed silently with exit status 0.
- Failure: `test_wake_rechecks_retained_gpu_layers_with_retained_worker_threads` failed at `vramd/core/lifecycle.py:842` because its `FakeWorker` fixture omits the `process` attribute accessed by the dead/quarantined-worker guard. This is currently a test-fixture contract mismatch; it does not establish a production worker failure.
- Other focused estimator/admission tests passed. No full Python suite, Node suite, hardware admission, live model or GPU test was run.
- Stop condition observed: testing stopped after this single bounded objective. No second Commander session was combined with it.
- Follow-up outside the test session: the fixture-only correction (`process = None`) was committed at `a55b6b9` (`test: complete retained worker fixture for WAKE admission`). This changes test setup only; it is not evidence that the regression tests pass.

### Session 6 — P4 focused measured-memory admission retest

- Date: 2026-12-08.
- Device: Desktop Commander `HRamosPC` (online; app 0.3.5).
- Repository: `~/projects/betterVRAMd`; remote `origin` = `https://github.com/napolonia/betterVRAMd.git`.
- Branch / code commit: `vmm-sleep-wake`, `a55b6b9e5ccc4fb4efe1d42a6322521fc7dcd7ae`; local `origin/vmm-sleep-wake` matched HEAD.
- Worktree: `config/default.toml` was modified before testing and was preserved. Its diff changes `gpu.max_vram_mb` from 1800 to 4000, `automatic_budget` from true to false, `minimum_free_vram_mb` from 512 to 0, and `[api].enabled` from false to true. No other worktree changes were reported.
- Commands:
  - `.venv/bin/python -m pytest -q tests/test_llama_estimator.py tests/test_measured_memory_admission.py`
  - `.venv/bin/python -m compileall -q vramd`
- Result: **19 passed in 0.31s**; pytest exit 0. Compileall completed silently; exit 0.
- Failures: none in this focused checkpoint.
- Scope limits: no full Python suite, Node suite, live model, hardware admission, GPU allocation, MTMD/projector reconstruction-failure injection, or recovery/quarantine test was run.
- Stop condition observed: the session ended immediately after the focused pytest and compileall commands. No second test objective was combined with this session.
- Interpretation: the focused estimator/measured-admission regression group now passes after the fixture-only correction. This is source-level regression evidence, not proof of actual measured-memory admission behavior on the GTX 1050 or of MTMD failure recovery.
- Next action: plan a separate bounded P4 live measured-memory admission runtime test. Keep MTMD/projector reconstruction failure and recovery/quarantine as a subsequent separate objective.

### Session 7 — P4 live measured-memory admission runtime test

- Date: 2026-12-08.
- Device: Desktop Commander `HRamosPC`, app 0.3.5. The first `model inspect` command caused sustained CPU use; attempting to retrieve its process output exceeded Desktop Commander's 10 MiB ReadBuffer limit, caused a JSON parse error and closed its stdio transport. Commander was restarted/reconnected. No application or GPU load was active during that interruption. Subsequent output was kept small or redirected to files.
- Repository: `~/projects/betterVRAMd`; branch `vmm-sleep-wake`; after `git pull --ff-only origin vmm-sleep-wake`, HEAD and origin matched at documentation commit `3d1aab1421bde20aab19ee689030aca2762e6acb`. The source code under test is the measured-admission implementation plus fixture fix at `a55b6b9e5ccc4fb4efe1d42a6322521fc7dcd7ae`; later commits in this session were documentation-only.
- Worktree: only the pre-existing user modification to `config/default.toml` remained. It sets `gpu.max_vram_mb=4000`, `automatic_budget=false`, `minimum_free_vram_mb=0`, and `api.enabled=true`. It was not changed.
- Hardware / baseline: NVIDIA GeForce GTX 1050, 4096 MiB. Before estimate/load, `nvidia-smi` reported 17 MiB used / 3991 MiB free; betterVRAMd's resource budget reported 3990.63 MiB available and **3478.63 MiB allocatable** after its 512 MiB VRAM runtime reserve. No model or worker was active. Registered target: Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M with matching BF16 mmproj.
- Commands:
  - `.venv/bin/python -m vramd resource budget --json`
  - `.venv/bin/python -m vramd resource estimate Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --json`
  - `.venv/bin/python -m vramd model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --quiet --json` (stdout/stderr captured in `/tmp/bettervramd-p4-session7-load.log`; llama.cpp output in `~/.local/share/vramd/logs/llama-server.log`)
  - Follow-up `.venv/bin/python -m vramd status`, `nvidia-smi --query-gpu=memory.used,memory.free,utilization.gpu --format=csv,noheader`, and bounded process/log inspection.
- Estimate result: PASS for measured-placement selection. The primary estimate's 33/33 GPU-layer placement was rejected by llama.cpp's no-allocation measurement at **4059 MiB VRAM**. Automatic admission selected **24/33 layers**. The resulting llama.cpp estimate reported **1168 MiB RAM and 3438 MiB VRAM**, with the BF16 projector included at **867 MiB estimated VRAM**. Estimated VRAM was 40.63 MiB below the 3478.63 MiB allocatable budget. The helper used `--device CUDA0`, `--threads 4`, context 2048 and parallel 1.
- Live load result: the CLI returned JSON `{"loaded_model":"Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M","state":"ready"}`. llama.cpp logs confirmed main-model/context creation, MTMD initialization completion, projector loaded, private worker IPC ready, and worker readiness (PID 11606). At `load-after-mtmd-initialization`, device-wide VRAM was **3771.92 MiB used / 323.95 MiB free**. This is approximately **293.29 MiB above** betterVRAMd's 3478.63 MiB allocatable budget, despite fitting physically in the 4096 MiB device. These are device-wide observations, not allocation-level attribution.
- Additional observation: llama.cpp logged `failed to fit params to free device memory: n_gpu_layers already set by user to 24, abort`, but continued loading and reported the worker ready. This warning did not abort the load; it should be investigated as part of admission/fit semantics.
- Cleanup: the one-shot `model load` CLI manager exited after returning ready and stopped the owned worker normally. Follow-up status showed no active/tracked worker and `nvidia-smi` returned to 66 MiB used / 3942 MiB free. No force-kill or config change was made.
- Result: **PARTIAL / P4 ADMISSION NOT ACCEPTED**. The measured helper correctly rejected 33 layers and reduced to 24, and the actual model/projector load reached ready. However, actual peak device-wide use exceeded the configured allocatable budget by about 293 MiB, leaving only about 324 MiB physical free. The estimate is therefore not yet conservative enough relative to the 512 MiB runtime reserve. Do not mark live admission as passed.
- Scope limits: no inference request was sent during this session; no full Python/Node suite or compileall was run; no retained-worker WAKE revalidation, MTMD reconstruction-failure injection, quarantine, or cleanup-failure test was performed.
- Stop condition: stop after this one P4 admission objective. The next step is to analyze the estimate-versus-actual peak discrepancy and determine a safe validation scenario; any code change requires explicit user authorization. Keep deterministic MTMD failure/quarantine as a separate later test objective.

### Session 8 — P4 retained-worker SLEEP/WAKE validation

- Date: 2026-12-08.
- Device: Desktop Commander `HRamosPC`, app 0.3.5.
- Repository: `~/projects/betterVRAMd`; branch `vmm-sleep-wake`; HEAD `5e41772760eaad6fa3299b41df284c846d066580`. Worktree contained only the user's pre-existing `config/default.toml` modification. It was not changed.
- Environment: NVIDIA GeForce GTX 1050, 4096 MiB. Initial `nvidia-smi` reported 17 MiB used / 3991 MiB free. Two registered models; target Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M with matching BF16 mmproj. No worker was active at test start.
- Persistent manager: `.venv/bin/python -m vramd shell --debug` (without a `VRAMD_MAX_VRAM_MB` override).
- Commands exercised inside the persistent shell: `status`; `model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M`; short bounded `run -n 8` requests; `status`; `model unload Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M`; final `status`; `exit`.
- Fresh load: passed. betterVRAMd reported the model ready, active, cached, worker running and tracked, and state awake. The llama-server process remained a child of the persistent manager (PID 11953). Its selected command line used `--n-gpu-layers 23`, context 2048, parallel 1, threads 4 and the matching BF16 projector.
- Initial inference and SLEEP: the request completed; llama.cpp logged inference timing and then manager-originated `SLEEP 2.0`. The log confirmed MTMD release, inference-context release, CUDA VMM weight unmap, and `SLEEP 2.0 completed: model weights are asleep; llama-server remains running`. Device-wide memory after unmap was 733.92 MiB used / 3361.95 MiB free. betterVRAMd status confirmed `Worker Running: Yes`, `Worker Tracked: Yes`, `Model State: sleeping`, and one retained model.
- Retained-worker WAKE: a subsequent short inference request triggered WAKE on the same worker. llama.cpp logged `wake-after-mtmd-reconstruction`, with 3699.92 MiB used / 395.95 MiB free, followed by `WAKE completed: model weights and inference context are ready`. The request then completed with prompt/eval timing. This is direct runtime evidence that the retained worker reconstructed MTMD and resumed inference after SLEEP.
- Second SLEEP: after the subsequent inference, betterVRAMd again sent `SLEEP 2.0`; MTMD and main context were released and CUDA VMM weights unmapped. The worker process remained alive and sleeping. Queue status showed 3 completed, 0 failed, 0 running, 0 queued, and no last error.
- Explicit unload: `model unload Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M` reported `Resources Released: Yes`. Final manager status showed 2 registered models preserved, no active model, worker not running, worker not tracked, model state unloaded, and 0 retained models. The persistent shell was exited cleanly.
- Final cleanup: no `vramd shell`, `llama-server` or `llama-worker` process remained. `nvidia-smi` reported 67 MiB used / 3941 MiB free, 0% utilization. The local config modification remained the only worktree change.
- Result: **PASS — retained-worker SLEEP/WAKE lifecycle and clean unload**. Fresh load, worker tracking, inference, manager-controlled SLEEP, retained-worker WAKE with MTMD reconstruction, post-WAKE inference, second SLEEP, explicit unload, registration preservation, process exit and VRAM release all passed.
- Scope limits: this session validates the lifecycle on the current configured environment, not conservative admission budgeting. The Session 7 measured-admission discrepancy remains unresolved and P4 admission remains blocked. No MTMD reconstruction-failure injection, quarantine, cleanup-failure, full Python/Node suite, or source changes were performed.
- Next testing objective: continue the P4 failure/recovery validation sequence as a separate bounded test. Do not mix failure injection into this successful lifecycle session.

### Session 9 — P4 deterministic recovery-test checkpoint

- Date: 2026-12-08.
- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; local checkout was synchronized through Session 8 docs commit `e3d0f0f0ff483a8dc1ddbafc00d52ef31a1865bc` before this test. User's local `config/default.toml` changes remain preserved.
- Test command:
  ```bash
  .venv/bin/python -m pytest -q \
    tests/test_sleep_wake_lifecycle.py::test_mmproj_wake_reconstruction_failure_quarantines_and_reloads_pool_worker \
    tests/test_sleep_wake_lifecycle.py::test_mmproj_wake_cleanup_failure_keeps_quarantined_worker_and_mapping \
    tests/test_sleep_wake_lifecycle.py::test_worker_start_retains_quarantined_state_when_failed_cleanup_times_out \
    tests/test_sleep_wake_lifecycle.py::test_lifecycle_shutdown_failure_preserves_active_mapping
  ```
- Result: **2 passed, 2 failed in 0.54s**. Startup cleanup-timeout quarantine retention passed; shutdown failure preserving active model mapping passed. Both MTMD WAKE failure-injection tests failed before reaching the injected backend WAKE failure: their mocked `select_model_configuration` returns `SimpleNamespace(feasible=True)`, but the lifecycle path reads `current_estimate.gpu_layers`, raising `AttributeError`. The two failure-injection scenarios therefore remain untested. This points to stale/incomplete test fixtures at the current call contract; it does not demonstrate a production MTMD recovery failure. No fixture or production code was changed.
- GPU observation while idle after tests: WSL `nvidia-smi` reported GTX 1050, 4096 MiB total, 33 MiB used / 3975 MiB free, 0% utilization; `nvidia-smi --query-compute-apps` returned no compute-process rows. `/dev/dxg` exists. This WSL-side snapshot cannot identify Windows DWM/desktop allocations or split host and guest accounting. An attempted PowerShell invocation was rejected by Commander command policy and did not execute; no Windows-host VRAM measurement was obtained.
- Result: **PARTIAL / BLOCKED**. Two adjacent fail-closed cleanup assertions passed, but the MTMD failure-injection tests did not reach their target path. No hardware failure injection was attempted, no model was loaded, and no application code or config was changed.
- Next: correct/validate the test fixture contract only with explicit implementation authorization, then rerun the two deterministic mocked failure tests. Separately, collect host and WSL GPU accounting using an approved Windows-side observation path before attributing Session 7's VRAM discrepancy.

### Session 10 — P5 CUDA temporary-pool build/component checkpoint

- Date: 2026-12-08.
- Device: Commander `HRamosPC`; llama.cpp checkout `~/llama.cpp`, build directory `build-cuda`.
- Build-cache verification:
  - `GGML_CUDA:BOOL=ON`
  - `GGML_CUDA_NO_POOL_VMM:BOOL=ON`
  - `GGML_CUDA_NO_VMM:BOOL=OFF`
  - `build-cuda/bin/llama-server` timestamp: 2026-12-08 10:08:08 UTC.
- Component test command: `ctest --test-dir ~/llama.cpp/build-cuda --output-on-failure -R 'test-cuda-vmm$|test-cuda-vmm-fault
- Date/time:
- Decisions captured:
- Open questions:
- Approved to proceed?:
- Result: NOT RUN

## 13. Final acceptance summary

| Priority | Status | Evidence / fix commit | Remaining blockers |
|---|---|---|---|
| P0 — Chat completion safety | PARTIAL | Live reasoning, context-overflow recovery and SSE cancellation paths passed | Broader interrupted-turn/retry matrix |
| P1 — Conversations / WebUI | PARTIAL | API CRUD, branch idempotency, attachment API and model lifecycle paths | Browser runtime unavailable; full UI acceptance |
| P2 — Monitoring | PARTIAL | API status/resource polling | Dashboard, stale telemetry and recovery UI |
| P3 — CLI | PARTIAL | Help, config, estimates, default-model piped chat | Shell completion/history, explicit shell load/unload, Ctrl-C and attachment UX |
| P4 — Multimodal recovery | PARTIAL / BLOCKED | 19 estimator/admission tests; retained-worker SLEEP/WAKE passed; 4 deterministic recovery/cleanup tests passed; explicit full-GPU rejection passed; repeat automatic load reached ready and unloaded cleanly | Session 7 peak discrepancy was not reproduced in Session 24 samples but remains unexplained; full Python suite 880 passed/9 failed |
| P5 — CUDA temporary pool | PARTIAL | `GGML_CUDA_NO_POOL_VMM=ON`, `GGML_CUDA_NO_VMM=OFF`; 2 CUDA VMM component/fault tests pass; live model-weight SLEEP/WAKE passed on same binary | Direct allocator-level evidence for ordinary temporary allocations using legacy pool remains outstanding |
| P6 — Tools/Plugins design | NOT RUN | | User-approved design gate outstanding |
| P7 — Library | PARTIAL | TXT upload/content/delete; PDF optional-dependency feedback | PDF extraction and durable snapshots/browser acceptance |

## 14. Resume instructions for a future chat

1. Read this file first.
2. Read docs/ROADMAP.md and docs/DEVELOPMENT_STATUS.md for scope and current evidence.
3. Check latest branch head and local git status; do not assume the previous session's commit is current.
4. Read the latest dated Results log and continue at the first NOT RUN, BLOCKED or unresolved FAIL item.
5. Never repeat a destructive test without checking whether it already ran and what state it left behind.
6. Update this runbook after each session with results, evidence and fix commits.
`.
- Result: **2/2 passed** — `test-cuda-vmm` (4.02s) and `test-cuda-vmm-fault` (0.63s), total 4.72s.
- Relevant live evidence: Session 8's betterVRAMd retained-worker run used the same `build-cuda/bin/llama-server` binary, loaded the model, completed inference, performed SLEEP with CUDA VMM weight unmap, woke the retained worker, reconstructed MTMD, completed inference and slept again. The current build cache confirms that run's binary was built with `GGML_CUDA_NO_POOL_VMM=ON` while model-weight VMM remained enabled (`GGML_CUDA_NO_VMM=OFF`).
- Result: **PARTIAL PASS**. Exact build options and CUDA VMM component/fault tests are confirmed; live model-weight SLEEP/WAKE on that build passed in Session 8. This does not yet directly instrument ordinary temporary allocations to prove they use the legacy pool under representative inference workloads. Do not mark the entire P5 runtime objective complete.
- No source/build changes were made. User's betterVRAMd config modification remains untouched. Final GPU state after this checkpoint was 51 MiB used / 3957 MiB free, 0% utilization, with no betterVRAMd or llama-server worker active.
- Next: if further P5 acceptance is required, use a bounded inference workload with allocator-level evidence distinguishing temporary allocations from model-weight VMM; otherwise retain P5 as partial. Continue P4 recovery after the test-fixture contract is authorized for correction.

### Session 5 — Priority 6 design gate
- Date/time:
- Decisions captured:
- Open questions:
- Approved to proceed?:
- Result: NOT RUN

## 13. Final acceptance summary

| Priority | Status | Evidence / fix commit | Remaining blockers |
|---|---|---|---|
| P0 — Chat completion safety | PARTIAL | Live reasoning, context-overflow recovery and SSE cancellation paths passed | Broader interrupted-turn/retry matrix |
| P1 — Conversations / WebUI | PARTIAL | API CRUD, branch idempotency, attachment API and model lifecycle paths | Browser runtime unavailable; full UI acceptance |
| P2 — Monitoring | PARTIAL | API status/resource polling | Dashboard, stale telemetry and recovery UI |
| P3 — CLI | PARTIAL | Help, config, estimates, default-model piped chat | Shell completion/history, explicit shell load/unload, Ctrl-C and attachment UX |
| P4 — Multimodal recovery | PARTIAL / BLOCKED | 19 estimator/admission tests; retained-worker SLEEP/WAKE passed; all 4 deterministic recovery/cleanup tests passed after test-only fixture correction | Measured-admission peak discrepancy remains; full lifecycle module has 4 unrelated stale fixture/assertion failures |
| P5 — CUDA temporary pool | PARTIAL PASS | Build flags confirmed; `test-cuda-vmm`, `test-cuda-vmm-fault`, and `test-model-vmm-transaction` passed; live model-weight SLEEP/WAKE passed on same binary | No allocator-level proof that ordinary temporary allocations use the legacy pool |
| P6 — Tools/Plugins design | NOT RUN | | User-approved design gate outstanding |
| P7 — Library | PARTIAL | TXT upload/content/delete; PDF optional-dependency feedback | PDF extraction and durable snapshots/browser acceptance |

## 14. Resume instructions for a future chat

1. Read this file first.
2. Read docs/ROADMAP.md and docs/DEVELOPMENT_STATUS.md for scope and current evidence.
3. Check latest branch head and local git status; do not assume the previous session's commit is current.
4. Read the latest dated Results log and continue at the first NOT RUN, BLOCKED or unresolved FAIL item.
5. Never repeat a destructive test without checking whether it already ran and what state it left behind.
6. Update this runbook after each session with results, evidence and fix commits.


### Session 11 — P4 deterministic MTMD recovery tests (fixture-only correction)

- Updated only the two mocked `select_model_configuration` return values in `tests/test_sleep_wake_lifecycle.py` to include `gpu_layers=4`, matching the retained worker's configured GPU layer count and the current WAKE admission contract. No production source, config, or build files changed.
- Test-only commit: `b6959f602f261d392c3a00b7604a4c8d67580fcc`.
- Commander checkout fast-forwarded from `c55ad8b` to `b6959f6`. The pre-existing `M config/default.toml` user modification remained untouched.
- Focused four-test command covering MTMD WAKE reconstruction failure/replacement, cleanup failure/mapping preservation, startup cleanup timeout, and shutdown failure: **4 passed in 3.07s**.
- Follow-up full `tests/test_sleep_wake_lifecycle.py` module run: **38 passed, 4 failed in 0.71s**. These failures are outside the two authorized fixtures: two older retained-WAKE tests have a registry fixture returning a bare `object()` without `mmproj_path`; the explicit-load test config fixture omits `threads`; and the force-placement test's expected mock call does not include the current optional sizing arguments and second thread-specific call. No changes were made to these unrelated fixtures/assertions.
- Interpretation: both previously blocked MTMD failure-injection scenarios now execute and pass. The cleanup-failure test confirms the quarantined worker remains in the pool and cache mapping is not released or replaced when stop fails. The recovery test confirms a failed worker is quarantined, stopped, removed from the pool, its cache mapping unloaded, and replacement loading requested.
- Result: **PASS for the targeted deterministic MTMD recovery/cleanup checkpoint**. P4 overall remains **PARTIAL / BLOCKED** because Session 7's live measured-admission peak still exceeded the configured allocatable budget. The four unrelated lifecycle-module failures are separately recorded and were not part of this fixture-only authorization.


### Session 12 — Full Python regression checkpoint

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `79bcf6e62afc596c678e9b4f845ab097f3e55c5f`.
- Initial worktree status: only the pre-existing user modification `M config/default.toml`; it was preserved.
- Command: `.venv/bin/python -m pytest -q --tb=short`.
- Result: **880 passed, 9 failed in 116.76s**.
- Failures:
  1. `tests/test_dashboard_feedback.py::test_gpu_budget_overcommit_is_explicit_and_available_in_runtime_settings` — source-text assertion expects the old exact `if current_estimate.feasible:` expression.
  2. `tests/test_manager_module_lifecycle.py::test_consecutive_manager_requests_sleep_then_wake_retained_worker` — fake worker has no shutdown configuration; cleanup raises while reading `shutdown_timeout_seconds`, so the second request never reaches the expected WAKE call.
  3. `tests/test_multi_model_lifecycle.py::test_switching_back_wakes_retained_model_after_sleeping_current_one` — mocked worker configuration omits `threads`.
  4. `tests/test_multi_model_lifecycle.py::test_per_model_context_and_threads_are_forwarded_to_worker_creation` — mock assertion expects the pre-thread-override call signature; actual call includes `threads=8`.
  5. `tests/test_multi_model_lifecycle.py::test_retained_worker_keeps_its_gpu_policy_when_woken_without_override` — test config double lacks `model_dump()`.
  6–9. Four lifecycle tests already identified in Session 11: two bare-object registry fixtures omit `mmproj_path`; the explicit-load config fixture omits `threads`; the force-placement mock assertion expects an outdated call count/signature.
- Interpretation: this run gives broad regression evidence (**880 passing tests**) but the suite is not green. Eight failures are visibly tied to stale mocks/fixtures or brittle source/call-shape assertions; the manager lifecycle test fails during cleanup because its fake worker lacks configuration required by the current shutdown path. These failures do not by themselves establish production defects, but they must remain open until validated with corrected fixtures/assertions or a separate runtime reproduction. No fixtures, assertions, production source, config, or build files were changed in this session.
- P4 remains partial: the targeted deterministic MTMD recovery tests pass, but measured-admission peak discrepancy remains unresolved. The full-suite result supersedes neither the earlier 882/43 checkpoint nor its distinct scope; it is a new post-admission Python run on this branch.
- Result: **PARTIAL / NOT GREEN**. Preserve all nine failures for the next scoped test-only triage; do not broaden fixture edits without authorization.


### Session 13 — Full Node regression checkpoint

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `1948d97652d46833383d4eea7b47f58690c9c6fa`.
- Command: `node --test tests/test_*.js tests/test_*.mjs`.
- Result: **43 passed, 0 failed, 0 skipped** in 1180.07 ms.
- Coverage included chat-context trimming and incomplete-turn attachment handling, composer keyboard/IME behavior, Markdown rendering, message actions, request-history restoration, and SSE parsing/cancellation/framing/error handling.
- The frontend package has no aggregate test script; the explicit Node test-file glob above ran all six `tests/test_*` JS/MJS test files present under `tests/`.
- No source, test, config, or build files changed. The pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS** for the current Node regression suite. This does not constitute full browser/WebUI acceptance.


### Session 14 — P3 interactive CLI smoke acceptance

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `1846dc477231a4f6bc9e054a9c8cb3622f3f053f`.
- Started persistent shell with `.venv/bin/python -m vramd shell --debug`.
- Interactive commands exercised: `help`, `version`, `status`, `model list`, `resource budget`, and `exit`.
- Results:
  - `help` displayed the interactive usage form `vramd> <command> ...` and the available command groups.
  - `version` returned `0.1.0`.
  - `status` reported running manager, both monitors active, 2 registered models, the expected Qwen2.5 coder default, no active model, no worker, unloaded model state, zero retained models, empty queue counters, and no last error.
  - `model list` displayed both registered models and sizes; default designation was correct.
  - `resource budget` returned live RAM/VRAM values and the configured 512 MiB runtime reserves; GPU placement was allowed.
  - `exit` closed the shell process cleanly.
- No model was loaded, no inference was sent, and no source/config/build files changed. The pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS for basic interactive TTY command dispatch and clean exit**. This does not yet cover Tab completion/history, command cancellation, redirection/piping inside the shell, or explicit shell load/unload workflows.


### Session 15 — P3 shell Tab completion/history interaction attempt

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `617d7f712a4923871e50704bcfd975f4c6502687`.
- Started `.venv/bin/python -m vramd shell --debug`.
- Attempted to send `mo<TAB>`, `history`, and an Up-arrow escape sequence through the Commander interactive-process input interface.
- The interface submitted each payload as a complete command line rather than delivering raw terminal key events. The shell therefore parsed `mo`, `history`, and the literal escape sequence as commands and returned argparse invalid-choice errors. This does **not** demonstrate a defect in the application's Tab completion or readline history; the interaction mechanism did not expose raw key events.
- Sent `exit`; shell process closed cleanly.
- No model was loaded, no inference was sent, and no source/config/build files changed. The pre-existing `M config/default.toml` user modification remains untouched.
- Result: **NOT VALIDATED / TOOLING LIMITATION**. Repeat only in a terminal path that forwards raw Tab and arrow-key events; do not treat these parser errors as product failures.


### Session 16 — P3 CLI help entry points and Python compile check

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `3de52f16e0a7c8a56fb5d180a6a8496e7c3c0d31`.
- Ran `.venv/bin/python -m vramd <command> --help` for `status`, `version`, `model`, `resource`, `run`, `chat`, `queue`, `cache`, `config`, and `shell`; every command returned exit code 0.
- Root `.venv/bin/python -m vramd --help` returned exit code 0.
- Ran `.venv/bin/python -m compileall -q vramd`; exit code 0.
- Help output was redirected to `/dev/null`; this confirms parser/help execution succeeds for each entry point, but does not independently verify every help phrase/default or wrapped formatting.
- No source, test, config, or build files changed. The pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS for CLI help entry-point execution and Python syntax compilation**. Detailed help-content assertions and raw TTY completion/history remain separate acceptance items.


### Session 17 — P3 configuration and read-only JSON CLI acceptance

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `c4a0c8c65509d9d3658baf8854d2076f333749ad`.
- Commands:
  - `.venv/bin/python -m vramd config validate`
  - `.venv/bin/python -m vramd model list --json`
  - `.venv/bin/python -m vramd resource budget --json`
- Results:
  - Configuration validation returned `Valid: Yes`.
  - JSON model listing returned both registered models, correct default designation, and the Qwen3.5 model's BF16 mmproj path/capability metadata. Both were unloaded; no worker was retained or running.
  - JSON resource budget returned valid structured fields for total/used/available/allocatable RAM and VRAM, GPU allowance, and the two 512 MiB runtime-reserve warnings.
  - Both manager-backed read-only commands started and stopped their manager cleanly.
- No model load or inference was performed. No source, test, config, or build files changed; the pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS for config validation and read-only model/resource JSON output**.


### Session 18 — P3 read-only queue/cache JSON acceptance

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `1dca45df44e0e3092a93cccc103f18a7dbac0e8d`.
- Commands: `.venv/bin/python -m vramd queue status --json`, `queue list --json`, and `cache status --json`.
- Results:
  - Queue status returned valid JSON with scheduler enabled and all lifecycle counters at zero.
  - Queue list returned an empty JSON array.
  - Cache status returned valid JSON with zero cached models and an empty model list.
  - Each manager-backed read-only command started and stopped the manager cleanly.
- No queue cancellation, cache clearing, model loading, or inference was performed. No source/test/config/build files changed; the pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS for read-only queue/cache JSON status and list paths**.


### Session 19 — P3 invalid CLI argument rejection

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `4b062ac8b609fe9e7e8392e7ad47b01e7d96ea40`.
- Verified that invalid values are rejected during argument parsing with exit code 2 and actionable minimum-value messages:
  - `run --predict 0`: token limit must be at least 1.
  - `chat --predict 0`: token limit must be at least 1.
  - `queue cancel 0`: request ID must be at least 1.
  - `model load example --threads 0`: thread count must be at least 1.
  - `resource estimate example --context 511`: context size must be at least 512.
- These cases rejected before manager startup; no model lookup/load, queue cancellation, or inference occurred.
- No source/test/config/build files changed. The pre-existing `M config/default.toml` user modification remains untouched.
- Result: **PASS for parser-level rejection of invalid token limits, request IDs, thread counts, and context sizes**.


### Session 20 — P4 estimate-only CLI path with multimodal model

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `9a88f8a04f1c36bf95d1abcf292d8af64b3c28cc`.
- Command: `.venv/bin/python -m vramd model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --estimate --gpu auto --json`.
- Result: command completed with exit code 0 and returned structured JSON. Automatic placement selected **24/33 GPU layers**, context 2048, parallel requests 1, threads 4; estimated RAM 1168 MiB and VRAM 3438 MiB. Current available budget reported by the estimate was 3584 MiB RAM and 3462.09 MiB VRAM.
- llama.cpp no-allocation measurement was included: CUDA0 model component 2571 MiB (1983 model + 83 context + 505 compute), Host model component 1144 MiB (1085 + 31 + 28), CUDA0 mmproj 867 MiB, Host mmproj 24 MiB. Projector inclusion was explicitly true.
- The estimate reports feasible, with a warning that execution-path allocations are not included and that this is not measured runtime usage.
- Follow-up `.venv/bin/python -m vramd status --json` confirmed 2 registered models, no active model, worker not running/tracked, model state unloaded, zero retained models, empty queue, and no last error. The manager started and stopped cleanly.
- No model weights were loaded and no inference was sent. No source/test/config/build files changed; the pre-existing `M config/default.toml` user modification remains untouched.
- Interpretation: **PASS for the estimate-only CLI/no-load behavior and multimodal no-allocation measurement integration**. This repeats the 3438 MiB estimate against 3462.09 MiB available but does not close the Session 7 runtime discrepancy, where actual device-wide use reached 3771.92 MiB during MTMD initialization.


### Session 21 — llama.cpp model VMM transaction regression

- Device: Commander `HRamosPC`; test tree: `~/llama.cpp/build-cuda`.
- Confirmed CTest discovery of `test-model-vmm-transaction` (test #73).
- Command: `ctest --test-dir ~/llama.cpp/build-cuda --output-on-failure -R 'test-model-vmm-transaction$'`.
- Result: **1/1 passed** in 0.02s (CTest total 0.04s).
- No source or build changes were made. This adds transaction-level VMM regression evidence but does not validate allocator selection for ordinary temporary allocations; P5 remains partial.


### Session 22 — Consolidated CUDA/model VMM CTest group

- Device: Commander `HRamosPC`; test tree: `~/llama.cpp/build-cuda`.
- Command: `ctest --test-dir ~/llama.cpp/build-cuda --output-on-failure -R 'test-cuda-vmm$|test-cuda-vmm-fault$|test-model-vmm-transaction$'`.
- Result: **3/3 passed** in 0.79s total:
  - `test-model-vmm-transaction`: passed.
  - `test-cuda-vmm`: passed.
  - `test-cuda-vmm-fault`: passed.
- This is a consolidated rerun of the model transaction, CUDA VMM behavior and CUDA VMM fault tests against the existing build tree. No source or build changes were made.
- Result: **PASS for the targeted VMM CTest group**. P5 remains partial because these tests do not instrument representative inference temporary allocations to prove their use of the legacy pool.


### Session 23 — P4 explicit full-GPU placement rejection

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `dfac81cf56f78bccdc9e8a4a3bf0a70f967c126d`.
- Command: `.venv/bin/python -m vramd model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --estimate --gpu max --json`.
- Result: command rejected the explicit full-GPU placement and exited 1 with: llama.cpp no-allocation estimate exceeds effective resource budget (**RAM 543.00/3584.00 MiB, VRAM 4059.00/3462.09 MiB**).
- Follow-up `.venv/bin/python -m vramd status --json` confirmed no active model, worker not running/tracked, model state unloaded, zero retained models, empty queue, and no last error. Manager start/stop was clean.
- No model allocation or inference occurred. No source/test/config/build files changed; the pre-existing `M config/default.toml` user modification remains untouched.
- Interpretation: **PASS for fail-closed explicit placement rejection before load**. This supports P4 admission preflight behavior, but does not close the live measured-admission discrepancy: the automatic 24/33 estimate was 3438 MiB while Session 7's actual MTMD initialization reached 3771.92 MiB device-wide.


### Session 24 — P4 automatic measured-admission repeatability check

- Device: Commander `HRamosPC`; branch `vmm-sleep-wake`; starting HEAD `0578c3ec3ff8c1fc76fdacdcef33ee89569155e9`.
- Pre-load `nvidia-smi`: GTX 1050, 4096 MiB total, 51 MiB used, 3957 MiB free, 0% utilization.
- Pre-load `resource budget --json`: 4096 MiB total, 139.27 MiB used, 3956.73 MiB available, **3444.73 MiB allocatable** after the 512 MiB reserve.
- In a persistent manager shell, `model load Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M --gpu auto` completed and reported the worker ready. No inference request was sent.
- A separate sampler recorded 408 `nvidia-smi` used/free readings over 67.157 seconds during the load. Highest reported used memory was **3133 MiB** and lowest reported free memory was **875 MiB**.
- After readiness, betterVRAMd `resource budget` reported **3221.6 MiB used**, 874.4 MiB available, and 362.4 MiB allocatable. The no-allocation estimate from Session 20 was 3438 MiB VRAM, 6.73 MiB below this run's pre-load allocatable budget; steady post-load manager usage was 216.4 MiB below that estimate.
- Telemetry note: at the same post-load point, betterVRAMd's used counter (3221.6 MiB) was about 88.6 MiB higher than `nvidia-smi`'s highest observed used counter (3133 MiB), while the free readings were nearly identical (874.4 vs 875 MiB). Do not attribute this difference to Windows host use without a host-side measurement.
- Explicit `model unload` reported `Resources Released: Yes`. `nvidia-smi` returned to 51 MiB used / 3957 MiB free. Shell exited cleanly; process listing showed no llama-server or sampler process.
- Interpretation: **PASS for automatic admission reaching ready and clean unload in this repeat**. Session 7's 3771.92 MiB used / 323.95 MiB free peak was not reproduced by this run's 408 `nvidia-smi` samples or the post-ready manager reading. Because Session 7 recorded a different, higher peak and host-vs-WSL attribution remains unavailable, conservative measured admission is not accepted yet. A short-lived peak between samples or telemetry-source differences have not been ruled out.
- No source, test, config, or build files changed. The pre-existing `M config/default.toml` user modification remains untouched.
