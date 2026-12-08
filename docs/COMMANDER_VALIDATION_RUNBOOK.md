# Desktop Commander Validation Runbook

> Temporary acceptance runbook for branch vmm-sleep-wake. Keep this file until the acceptance campaign is complete. Record results here so a new chat can resume without reconstructing the plan.

## 1. Purpose and rules

This campaign validates implemented priorities against the actual local application, browser, model runtime and CUDA hardware. Automated tests are necessary but do not replace interactive or hardware acceptance.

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
- Date/time:
- Branch / commit:
- Python suite:
- Node suites:
- Compileall:
- CLI/config smoke:
- Result: NOT RUN
- Notes / evidence:

### Session 2 — Priorities 1, 2 and 7 (browser)
- Date/time / branch / commit:
- P1-A / P1-B / P1-C / P1-D / P1-E / P1-F:
- P2:
- P7:
- Result: NOT RUN
- Failures / fixes / evidence:

### Session 3 — Priority 3 (CLI)
- Date/time / branch / commit:
- P3-A / P3-B / P3-C / P3-D:
- Result: NOT RUN
- Failures / fixes / evidence:

### Session 4 — Priorities 0, 4 and 5 (live model / GPU)
- Date/time / branch / commit:
- Model / mmproj:
- llama.cpp commit / binary / build flags:
- P0-A / P0-B / P0-C / P0-D:
- P4 / P5:
- Result: NOT RUN
- Failures / fixes / evidence:

### Session 5 — Priority 6 design gate
- Date/time:
- Decisions captured:
- Open questions:
- Approved to proceed?:
- Result: NOT RUN

## 13. Final acceptance summary

| Priority | Status | Evidence / fix commit | Remaining blockers |
|---|---|---|---|
| P0 — Chat completion safety | NOT RUN | | |
| P1 — Conversations / WebUI | NOT RUN | | |
| P2 — Monitoring | NOT RUN | | |
| P3 — CLI | NOT RUN | | |
| P4 — Multimodal recovery | NOT RUN | | |
| P5 — CUDA temporary pool | NOT RUN | | |
| P6 — Tools/Plugins design | NOT RUN | | |
| P7 — Library | NOT RUN | | |

## 14. Resume instructions for a future chat

1. Read this file first.
2. Read docs/ROADMAP.md and docs/DEVELOPMENT_STATUS.md for scope and current evidence.
3. Check latest branch head and local git status; do not assume the previous session's commit is current.
4. Read the latest dated Results log and continue at the first NOT RUN, BLOCKED or unresolved FAIL item.
5. Never repeat a destructive test without checking whether it already ran and what state it left behind.
6. Update this runbook after each session with results, evidence and fix commits.
