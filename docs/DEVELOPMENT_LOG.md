## 2026-12-13 — Reconcile software regression failures and close software validation

- Reviewed the full Python regression report: the earlier run had 51 failures across CLI progress reporting, dashboard Advanced settings refresh, manager test fixtures, sleep/wake lifecycle fixtures, calibration fixture identity, and projector-persistence mocks.
- Corrected the CLI lifecycle reporter construction and limited lifecycle progress output to interactive chat; repaired fixture initialization/expectations to match the current manager and resource contracts; aligned calibration fixtures with the evidence model identity; updated projector-persistence mocks to the diagnostics inspection method; and added a worker-PID consistency guard before calibration request submission.
- Preserved the Advanced editor's state contract: retry initial rendering until the first successful schema-backed render, but do not rebuild already-rendered controls after a transient schema refresh failure.
- User-run focused Python regression set: **233 passed**. User-run complete Python suite: **1,184 passed in 135.19s**. User-run complete JavaScript suite: **107/107 passed**. The focused Python result is included in the full Python total.
- Source fixes were committed on `vmm-sleep-wake` in `5879547` and `9d240b2`. No local build, model load, inference, GPU query, or hardware acceptance was performed for this software regression closeout.
- P4 calibration source implementation is now software-regression-tested, but managed multimodal image inference and repeated retained-worker SLEEP/WAKE remain unvalidated. Keep the production profile registry empty and ordinary image-bearing requests fail-closed. Do not repeat the completed 15-run calibration matrix.
- Advanced editor focus retention has source regression coverage; manual browser confirmation remains pending.

## 2026-12-11 — Validate SLEEP-before-unload on both UI paths

- The user enabled `[worker].sleep_before_unload` and tested both Models → Manage → Unload and the top-bar Unload action against real GPU-resident workers.
- API logs confirmed the required order for both workers: SLEEP 2.0 succeeded, the worker state changed to sleeping, and only then was the worker process group stopped.
- Both unload actions completed successfully. The user explicitly confirmed that the PC did not crash or freeze during either operation.
- **Live hardware/browser acceptance: PASS for both unload entry points.** This closes the previously pending user-visible hardware check for the safeguard.
- The focused automated regression tests for ordering, skip conditions, failure preservation, shutdown ordering and config propagation have been added but have not yet been run. This documentation does not claim those tests passed.
- The safeguard remains opt-in with default `false`; no default lifecycle behavior or admission policy was changed.

## 2026-12-11 — Reconcile CUDA pool diagnostic runtime attempt

- The matching llama.cpp CUDA `llama-server` target was built successfully with the diagnostic instrumentation.
- A runtime attempt with `GGML_CUDA_POOL_STATS=1` included real text inference, but no pool-stats lines appeared.
- Confirmed that the worker inherited the environment variable, the mapped library contains the instrumentation string, and the worker's mapped library inode matches the built library on disk. The absence of logs therefore remains unexplained; it is not evidence by itself that the pool allocator was unused.
- Next step is source-level tracing of actual allocation call paths and compile-time flags, including whether compute allocations bypass `ggml_cuda_pool_leg` through direct CUDA allocation, graph capture, VMM, or another path. Do not request another GPU inference run until this trace identifies a specific diagnostic need.
- The 512 MiB reserve, local configuration, and admission logic remain unchanged. P4 measured admission remains blocked.

## 2026-12-11 — Add optional SLEEP before worker unload

- Added persistent `[worker].sleep_before_unload` configuration, default `false`, exposed through the existing Advanced settings schema/editor and runtime-editable only while workers/cache are unloaded and the queue is idle.
- When enabled, an awake, healthy worker with GPU-offloaded layers is put to SLEEP before explicit unload/unregister and application shutdown. Already sleeping and CPU-only workers skip the extra SLEEP.
- A failed SLEEP aborts teardown and preserves the tracked worker/mapping rather than proceeding to potentially problematic VRAM-resident process termination. Quarantined workers skip SLEEP because the worker API rejects it and retain the existing cleanup path.
- Added focused tests for sleep-before-stop ordering, skip conditions, failure preservation, shutdown ordering and config propagation. Tests have not been run; browser and real-hardware acceptance remain pending.
- This is an opt-in workaround for the user's host-specific observation that stopping a VRAM-resident worker can block the PC, while SLEEP releases VRAM reliably. No default lifecycle behavior changes until the user enables the setting.

## 2026-12-11 — First real mmproj image-inference acceptance

- The user completed the first real image-inference test with Qwen3.5 4B and its matching BF16 mmproj. This closes the previously untested real projector/inference path; earlier projector metadata and mock-runtime compatibility states were not treated as runtime proof.
- The user submitted a photograph containing a *Bolacha Belga* cookie box and two matching grid-pattern cookies. The model's description correctly identified the box, the two cookies, and the surrounding scene.
- The observed lifecycle matched the required manager-controlled behavior: the model started asleep, woke for the request, restored/used the mmproj, completed image inference and returned its answer, then automatically returned to sleep. The user explicitly accepted this as the intended model lifecycle.
- **Accepted:** real end-to-end image inference with the exact model/projector pair; projector wake/reconstruction; automatic post-inference sleep. This is user-observed live hardware acceptance, not mock evidence.
- **Separate UI follow-up:** the answer appeared only once generation had finished instead of progressively displaying thinking/output tokens as normal text chat does. Investigate multimodal response streaming/display separately; do not disturb the now-confirmed sleep/wake/projector lifecycle.
- This result does not close P4 measured-memory admission: the historical 512 MiB reserve overrun and CUDA/NVML telemetry discrepancy remain open. It also does not by itself resolve the separate exact-text smoke-response mismatch recorded in the P4 investigation.

## 2026-12-11 — Add opt-in CUDA pool and synchronized phase diagnostics

- Added diagnostic-only allocator accounting to the matching llama.cpp fork, branch bettervramd-vmm:
  - Commit c65489de1b82a4035b04d75f58cbac4c739895e9 adds GGML_CUDA_POOL_STATS=1 logging to ggml_cuda_pool_leg.
  - Per-device cumulative counters distinguish requested bytes, fresh allocation count/bytes, cache reuse count/bytes, frees, current pool bytes, checked-out bytes, cached bytes, cache-full direct frees, and cache flushes/bytes.
  - The option is disabled by default. It changes no allocation policy, cache capacity, reserve, or admission behaviour. The pool's existing 5% look-ahead is measured, not altered.
- Added synchronized, timestamped phase snapshots to llama.cpp server-context:
  - Commit eb8aa951d36f92e96a35959eb912ff96b0f4d62e synchronizes the active llama_context before device-wide backend memory reads, adds timestamp_us, and records the first successful MTMD batch encode.
  - Load, wake, and pre/post MTMD-release snapshots now synchronize the live context where one exists. Phases after context destruction remain no-context samples because there is no live context to synchronize.
  - These backend device-wide readings use the CUDA backend's cudaMemGetInfo path. They are not per-allocation totals.
- NVML remains the independent betterVRAMd GPUMonitor source. Its existing polling is not triggered synchronously by the llama-server phase markers; timestamped CUDA samples can be correlated with nearby NVML samples, but an exact same-instant NVML/CUDA pair is not yet implemented.
- No build or runtime GPU validation has been performed for these diagnostic changes. No local config was changed and no admission logic or 512 MiB reserve was modified.
- Next: build the matching llama.cpp fork, then run one controlled Qwen3.5 + mmproj diagnostic session with GGML_CUDA_POOL_STATS=1 inherited by the worker. Collect allocator counters, timestamped CUDA phase samples, and the closest NVML monitor samples. Only after inspecting that trace decide whether tighter event-triggered NVML sampling is needed.

## 2026-12-11 — Continue P4 allocation audit: active Qwen paths and CUDA pool

- Reviewed betterVRAMd worker command construction and the matching llama.cpp fork source (napolonia/llama.cpp, branch bettervramd-vmm, HEAD 30d5b68). The worker pins context size, F16 K/V cache, KV offload, non-unified KV, GPU layers, threads and parallel requests, but does not pass batch/ubatch overrides. The fork defaults are n_batch=2048 and n_ubatch=512; the estimate-only helper uses the same common defaults and matching context options.
- For the ordinary completion worker, llama_context initializes embeddings, next-token embeddings, layer-input extraction, and both optional device-side extraction buffers disabled. The optional layer-input and next-token device allocations therefore are not active in this path unless a later API explicitly enables them.
- The context output buffer is allocated through the CPU buffer type or the output device's host-buffer type. The context memory breakdown classifies it by that host buffer type; it is not an ordinary CUDA VRAM allocation and should not be blamed for the device-wide overrun.
- The principal active VRAM categories are model-weight VMM mappings, model context memory (including KV and Qwen3.5 recurrent state), and scheduler compute buffers. The MTMD estimate separately includes projector model weights plus shared MTMD backend compute buffers.
- llama-fit-params --fit-print constructs a no-allocation model/context and reports the model, context, and compute breakdown. llama_context::memory_breakdown() reports scheduler compute buffer sizes, but it does not report CUDA temporary-pool capacity, unused cached pool blocks, or the allocator's allocation look-ahead.
- **Concrete undercount candidate:** the validated P5 build uses GGML_CUDA_NO_POOL_VMM=ON, which makes CUDA temporary allocations use ggml_cuda_pool_leg while model-weight VMM remains enabled. A fresh legacy-pool allocation requests 1.05 times the requested size (rounded to 256 bytes); freed blocks are retained in a pool of up to 256 entries for reuse. The memory breakdown reports active scheduler buffer sizes, not this extra allocation padding or cached blocks. This can make actual device-wide CUDA usage exceed the no-allocation compute estimate. A 5% uplift would equal about 100 MiB on roughly 2,000 MiB of fresh temporary allocations, but this is only a scale comparison, **not proof** that it caused the historical 100.05 MiB reserve overrun. Retained differently-sized prompt/token graph buffers could add further cache residency.
- CUDA cudaMemGetInfo is used both by the CUDA backend's device-memory query and the VMM wake preflight. betterVRAMd's GPUMonitor independently reads NVML. Both are device-wide views, but the historical readings were not captured as a synchronized pair; the external one-second sampler can also miss short-lived peaks. Neither API should be treated as a per-allocation ledger.
- Next diagnostic step: add temporary source-level counters for legacy-pool fresh allocations, requested versus actual bytes, cache hits, cached bytes and pool total; capture paired NVML and CUDA free/total/used readings after cudaDeviceSynchronize() at model-weight load, context/KV/recurrent creation, scheduler reserve, MTMD initialization, first image encode, and post-SLEEP/WAKE phases. Keep per-allocation categories separate from device-wide totals. Do not change admission logic or the 512 MiB reserve until the trace identifies the missing bytes.
- P4 remains **BLOCKED / NOT ACCEPTED** pending a synchronized runtime trace and repeatable reserve-respecting result. The separate exact-text response mismatch (.) instead of (OK) remains a distinct P4 investigation item.

## 2026-12-11 — Complete Monitoring operational acceptance

- The user accepted the Monitoring runtime summary and per-worker diagnostics across startup, awake, sleeping, multiple retained workers, and fully unloaded states. Active model, default model, retained/awake/sleeping counts and per-worker states were consistent.
- The user accepted live RAM/VRAM telemetry transitions after startup, load, SLEEP (VRAM to RAM), WAKE (RAM to VRAM), and unload, as well as manual refresh and per-card update timestamps.
- The local API stop/restart behavior was accepted: while stopped, last-known readings remain visible and refresh does not report success; after restart, reloading the browser restores the connection. The user clarified that the local app's browser tab is not expected to remain in use after intentional shutdown, so elaborate background reconnection is not required.
- The startup API indicator now probes the lightweight `/health` endpoint independently of the full monitoring refresh. The user confirmed that it turns green promptly.
- Fixed static dispatch for `/assets/model-selection.js`. The user confirmed both Chrome console errors (404 and resulting JavaScript MIME refusal) are gone. Regression coverage was added for the health-first connection check and asset response.
- Focused validation evidence already reported by the user remains: dashboard feedback **60/60** and Monitoring/chat interaction suite **37/37**. New regression assertions were added for the latest health and static-dispatch fixes; those additions have not been separately run by the assistant.
- Priority 2 is now **COMPLETE**. The host freeze during model unload remains an explicitly accepted Windows/driver environment limitation, not an application defect.
- Relevant implementation commits: `4f761d6`, `2390ea2`, `aca117a`. Documentation closeout commits: `8d6c79f`, `f94a04c`.

## 2026-12-11 — Complete and retire detachable Mock Runtime plan

- Reconciled the disposable multi-model Mock Runtime into the canonical roadmap and development status. The harness is isolated under `tools/mock_runtime/`; the real manager, lifecycle, scheduler, resource-budget calculation, API and WebUI are exercised with deterministic in-process workers and synthetic metadata/telemetry.
- Recorded the accepted capabilities: multi-model residency and one-awake enforcement, paced inference/reasoning, queue ordering and cancellation, failure/recovery scenarios, constrained resource telemetry, projector compatibility fixtures, and launch-time `drain_active` / `fair` scheduler policies.
- The user ran the focused Python suite: **66 passed in 9.16s**. The WebUI JavaScript syntax check passed and the focused interaction suite passed **34/34**. The user manually accepted the projector labels/colours in Registry, Manage and Set Projector, and confirmed the `fair` policy and the previously exercised queue/model-selection/cancellation flows.
- Audited the production boundary: normal `vramd` runtime modules do not import the mock harness. The generic `ManagerDependencies` injection seam and generic projector-preview/metadata behavior remain production capabilities; no mock-specific config, mock API mode, persistent mock registry entries, runtime dependencies or normal-UI mock controls were added. The pre-existing Chat-only Demo selector remains independent.
- Retained the limitation that simulated projector metadata cannot establish real compatibility. A projector becomes runtime-verified only after the actual model/projector pair loads and completes real multimodal inference. No real model, CUDA, NVML or GPU allocation was used for this mock acceptance.
- Deleted `docs/MOCK_RUNTIME_PLAN_TEMP.md` after reconciling its durable decisions, architecture, acceptance evidence and limitations. This closeout does not reorder or close any remaining P0–P7 work.

## 2026-12-08 — Validate branch idempotency and cover pending-prompt restoration

- The user ran `tests/test_dashboard_feedback.py tests/test_conversation_api.py tests/test_conversation_branching.py -q`: **109 passed in 29.23s**. This includes the schema-v4 migration, same-payload replay, changed-payload HTTP 409, and existing dashboard branch recovery regressions.
- Continued the reload audit: a branch may be durably created while its target prompt is still unsubmitted. The browser restores this as a pending branch turn, hydrates its attachments, keeps the composer read-only, and resubmits using the persisted branch-scoped client message ID and saved content rather than creating a second user message.
- Added a focused dashboard source regression for that restart/reload contract. It awaits the next collective validation run; no live browser or model test was performed.

## 2026-12-08 — Bind branch idempotency to the complete request

- Audit found that the server checked a branch operation ID against its source conversation, selected message, and action, but did not compare edited text or generation settings. A client reusing the same key with changed intent could receive the earlier branch as if the new request had succeeded.
- SQLite schema v4 stores a SHA-256 fingerprint of the canonical branch request. Identical retries return the existing branch; changed content, target inclusion, or generation settings using the same operation ID return HTTP 409.
- The check runs before attachment staging on the normal retry path, and the database transaction repeats it to cover concurrent requests. Existing schema-v3 operation records migrate with a null fingerprint and retain legacy retry behavior.
- Added database and HTTP regression coverage for same-payload retry and changed-content/settings conflicts. Tests await the next collective validation run; no model or GPU activity is required.

## 2026-12-08 — Reuse branch idempotency keys after uncertain responses

- Edit/Regenerate now fingerprints the source conversation, selected message, operation, edited text, and effective generation options.
- A retry with the same intent reuses its original operation ID. This covers the case where the server commits the branch but the HTTP response is lost; the server's existing idempotency record returns the same branch rather than creating a duplicate.
- Changing the prompt or generation options creates a new operation identity. Cancelling an edit clears its retry identity; successful branch opening clears it before inference resubmission.
- Added focused dashboard source regression coverage. The new implementation and tests await the next collective validation run. No model or GPU activity is required.

## 2026-12-08 — Distinguish branch creation from branch opening failure

- The Edit/Regenerate flow now retains the created branch identity after the API confirms creation.
- If opening that branch subsequently fails, the UI reports that the branch exists and remains in conversation history instead of incorrectly saying branch creation failed. This avoids misleading users into retrying an operation that already succeeded.
- Added a focused dashboard source regression test for both outcomes.
- User ran the focused dashboard suite immediately before this change: **49 passed**. The new regression test and source change await the next collective validation run. No model or GPU activity is required.

## 2026-12-08 — Fix CLI regression failures from full-suite run

- Restored the cache-clear help phrase describing cached model mappings from RAM.
- Clarified chat's active-model-then-default-model fallback in help output.
- Fixed `~/` model path completion to resolve through `Path.home()`, while preserving the literal `~/` prefix in candidates. This also makes the helper deterministic under a patched home directory.
- Corrected the shell-help regression assertion to expect an actual newline rather than the two-character backslash-n sequence; the shell renderer already emitted the correct newline.
- Changes were made from the user's four reported failures. The full suite has not yet been rerun after these fixes.

## 2026-12-08 — Accessible model-load progress announcements

- Model-load progress messages now expose a polite status live region; terminal load failures use an assertive alert. Updates remain text-only and preserve the existing visual progress panel.
- Added a focused dashboard source regression test for the live-region semantics.
- Tests and full-browser/assistive-technology acceptance have not been run. No model was loaded and no GPU operation was performed.

## 2026-12-08 — Clarify model, resource and queue command help

- Model registration help now labels the positional model file as `GGUF_PATH`, explains that registration does not load model weights, documents the optional projector path, and gives the follow-up load command.
- Resource estimate labels its target as `MODEL` and explains that it must be a registered model name.
- Queue cancellation labels its argument as `REQUEST_ID` and points users to `vramd queue list` as the source.
- Added help-output regression assertions for these command explanations. Tests have not been run; changes remain queued for collective validation. No builds, model loads, inference, or GPU operations were performed.

## 2026-12-08 — Complete model registration path completion

- Extended interactive readline completion to list filesystem entries for the required `model register PATH` argument and the optional `--mmproj PATH` value.
- Directory candidates include a trailing path separator, while file suggestions are restricted to `.gguf`; completion is limited to the supported path-valued positions and does not suggest a second positional model path.
- Added a focused regression test using temporary model/projector files and confirming unrelated file types are excluded. Tests have not been run; this change remains queued for the next collective validation session. No builds, model loads, inference, or GPU operations were performed.

## 2026-12-08 — Clarify CLI command help and examples

- Added copyable `vramd run "..."` examples to make the required positional prompt and shell quoting explicit; documented image input alongside it.
- Added common `model load` and `resource estimate` examples, including the no-load `--estimate` path.
- Clarified that implicit run/chat model selection uses the active model first and the configured default model otherwise; corrected the interactive chat banner to display the same resolved model as inference.
- Added parser-help regression coverage. Tests and CLI runtime smoke checks have not been run.

## 2026-12-08 — Show per-card RAM/VRAM telemetry freshness

- Added separate Live, Stale, and Unavailable states to the RAM and VRAM cards in Monitoring.
- When the resources endpoint fails, retain the last successful values only when they were complete and explicitly mark them stale with the last-success timestamp and refresh error; incomplete or missing telemetry remains Unavailable.
- Added focused source regression assertions and updated the Priority 2 roadmap/status records.
- Tests and full-browser acceptance have not been run. No model or GPU activity is required.

## 2026-12-08 — Reject regeneration of nonterminal conversation turns

- Tightened the Edit/Regenerate branch API so Regenerate verifies the saved assistant outcome is terminal, rather than treating the mere presence of an assistant row as completion.
- Plain-text legacy answers and completed responses with reasoning metadata remain eligible; failed, cancelled, incomplete and interrupted outcomes remain eligible for deliberate retry. Explicit in-progress/unknown outcome states are rejected with HTTP 409.
- Added a regression test asserting a running assistant outcome cannot create a branch and leaves the source conversation unchanged.
- Tests have been authored but not executed. No model or GPU activity is required.

## 2026-12-07 — Chat model routing and follow-up investigation

- Changed implicit inference model resolution to prefer the currently active/loaded model, falling back to the persisted default only when no model is active. Applied to manager-level inference, streaming and non-streaming completion routes, and queued API request submission.
- Updated the Chat model picker hint and capability selection to reflect the active model when no explicit model is selected.
- Added API regression coverage for active-model preference and default fallback. Tests, JavaScript checks, and browser validation were not run.
- Qwen Aggressive failure with Thinking disabled remains under investigation. The WebUI/API deliberately sanitize backend exceptions; the request ID must be correlated with the application log to identify whether the failure occurs during template application, tokenization, or generation. No speculative backend workaround was applied.
- Recorded a future idea for a bounded thinking-token budget with reserved final-answer capacity in FUTURE_IDEAS.md. A naive reduction of max_tokens is explicitly not considered sufficient.

## 2026-12-07 — Add opt-in GPU budget overcommit

- Added a session-only WebUI setting, **Allow GPU budget overcommit**, disabled by default. When enabled with GPU telemetry available, explicit maximum GPU offload and automatic placement may exceed betterVRAMd's effective VRAM admission budget.
- The override bypasses only the software VRAM budget check. It does not bypass GPU detection/enablement, RAM limits, or the estimator's KV-cache and recurrent-state safeguards. The estimate and effective budget remain visible, and the warning explains that CUDA allocation can still fail when physical free VRAM is insufficient.
- Added selector, runtime-config and dashboard source regression tests. Tests, JavaScript syntax checks, browser acceptance and GPU loading were not run; they remain reserved for the consolidated validation session.

## 2026-12-07 — Make quiet model loading suppress console logs

- Quiet model loading now disables the application's console logger as well as the CLI lifecycle reporter. File logging remains enabled, so diagnostics are retained without appearing in the terminal.
- Added regression coverage for the quiet load handler's logging policy. Tests were not run; validation remains reserved for the consolidated session.

## 2026-12-07 — Add JSON output to version command

- Added `vramd version --json`, emitting a single JSON object with the version field while preserving the existing plain one-line output by default.
- Added regression coverage for both output modes and confirmed the command remains manager-free by construction. Tests were not run; validation remains reserved for the consolidated session.

## 2026-12-07 — Explicit PDF text extraction for Library attachments

- Added an optional `pypdf` dependency in `requirements-pdf.txt` and a dedicated extraction service. PDF input remains capped by the Library's 10 MiB source limit; extraction is limited to 100 pages and 128 KiB of UTF-8 output.
- Added explicit API extraction at `GET /v1/library/{file_id}/extract`. The browser Library picker now permits TXT, Markdown and PDF attachments, verifies extracted text size and SHA-256, and accounts for extracted text—not compressed PDF file size—against the combined chat budget.
- The conversation API independently extracts the verified source PDF, treats extracted text as untrusted context, and stores a server-generated text snapshot with its own digest and extraction method. Follow-up turns can use that snapshot after the original Library file is deleted. Client-supplied snapshots remain rejected.
- Password-protected, malformed, empty and scanned/image-only PDFs are rejected; OCR is not implemented. The pypdf parser runs in-process, so input/page/output bounds are not a hard CPU/memory sandbox for malicious PDFs. The roadmap records subprocess isolation as a possible hardening step.
- Added unit, API/conversation and dashboard source regression coverage. **No tests, syntax checks, builds or browser validation were run**; all new coverage remains reserved for the user's consolidated validation session. No model or GPU activity occurred.

## 2026-12-07 — Simplify model list and interactive inference output

- Replaced the full 19-column human-readable model registry table with a focused four-column summary: name, size (MB), state, and default selection. Full metadata remains available through `model info` and `model list --json`.
- Removed the oversized chat panel and horizontal response separators. Chat now starts with one concise instruction line and renders `You>` / `Assistant:` labels around the conversation.
- Removed the one-shot inference request banner; generated content is now the primary CLI output.
- Disabled console logging for CLI-managed run/chat sessions and the interactive management shell. Existing file logging remains enabled, preserving lifecycle diagnostics without interleaving INFO messages with the response.
- Added regression coverage for compact model listing, preservation of full JSON metadata, and console-log isolation. **No tests or compilation were run**; validation remains deferred to the agreed consolidated session.

## 2026-12-07 — CLI cache output consistency

- Migrated `cache status` and `cache clear` from direct object printing to the shared ASCII output helper.
- Added `--json` support to both cache subcommands, matching the model/resource/queue/config command groups.
- Added regression coverage for cache status ASCII rendering and JSON serialization. **No tests or compilation were run**; validation remains reserved for the consolidated session.

## 2026-12-07 — CLI quiet mode

- Added `--quiet` to leaf command parsers, including inference, model management, and the interactive shell.
- Quiet one-shot inference omits the request banner and decorative separators while retaining concise Reasoning/Response labels and generated text; output is newline-terminated.
- Quiet chat omits the startup panel, instructions, prompt decoration, and nonessential image/context notices while retaining user interaction, model output, and stderr errors.
- Quiet model loading suppresses lifecycle progress but retains the structured completion result (including JSON when requested).
- Quiet shell startup omits its greeting panel and prompt decoration; commands and errors remain functional.
- Added regression coverage for quiet lifecycle suppression, inference stream formatting, and parser acceptance. **No tests or compilation were run**, preserving the consolidated validation session.

## 2026-12-07 — CLI lifecycle, cancellation, and inference presentation

- Added a dependency-free lifecycle reporter: interactive terminals update one stderr line using carriage returns; redirected output receives plain stage-per-line messages without ANSI control sequences.
- Routed model-load progress callbacks through the shared reporter while preserving stdout for the structured completion result.
- Added a shared inference stream presenter that renders explicit model-emitted `thinking` events under a Reasoning heading and `content` events under Response/Assistant. Unknown event channels are ignored; no hidden/internal model state is exposed.
- Chat now consumes typed events rather than flattening every delta into the content callback. Multimodal `run` uses the typed event callback as well.
- Ctrl-C during generation requests cooperative cancellation and returns exit status 130 for one-shot inference; chat exits rather than immediately starting another request. Acknowledged cancellation is presented on stderr, and partial output is closed cleanly before errors are shown.
- Centralized interruption handling in the manager-backed CLI execution wrapper so other commands also return status 130 and still execute application cleanup.
- Added regression coverage for TTY/non-TTY lifecycle formatting, reasoning/final separation, cancellation, and interrupt exit status. **No tests were run**, preserving the agreed consolidated validation session.
- Settled the rendering decision: retain the standard library and existing ASCII output layer; no Rich/Textual dependency added.

## 2026-12-07 — CLI completion regression coverage

- Extracted argparse command-tree completion candidate selection so it can be tested independently of the platform readline implementation.
- Added regression coverage for top-level commands, model subcommands, and leaf-command options.
- Interactive Tab behavior and history file permissions still require the consolidated local validation pass; no tests were run during implementation.

## 2026-12-07 — Interactive CLI shell history and completion

- Added optional `readline` integration for interactive shell sessions, with persistent history and completion based on argparse's registered commands, subcommands, and options.
- History is stored under `$XDG_STATE_HOME/bettervramd/shell_history` or `~/.local/state/bettervramd/shell_history`; directory and file permissions are restricted where supported.
- Non-TTY sessions and platforms without `readline` retain the standard `input()` behavior without history setup.
- Added tests for XDG/default history-path selection and non-TTY fallback. Tests have not been executed and remain part of the consolidated validation session.

## 2026-12-07 — Narrow-terminal CLI tables

- Added terminal-width-aware truncation to the shared ASCII table renderer. Interactive terminal output shortens oversized cell values to fit the detected width; redirected output keeps complete values for logs and scripts.
- Added regression coverage for narrow-width output and for preserving full values when no width limit is requested.
- Confirmed the CLI model-load progress callback matches the manager's actual `load_model(..., progress_callback=...)` interface.
- Tests were not executed; validation remains grouped with the user's planned consolidated test session.

## 2026-12-07 — CLI inference and shell presentation

- Added ASCII request metadata and response separators to one-shot `run` and interactive `chat` without changing token streaming or inference payloads.
- Added an ASCII command overview when entering the interactive management shell.
- Model loading now forwards the manager's real lifecycle stage/message callbacks to stderr, keeping stdout available for machine-readable command output.
- Source and regression tests remain unexecuted pending the user's consolidated non-GPU test session. No GPU operation was performed.


## 2026-12-07 — CLI structured-output foundation

- Added a shared dependency-free terminal renderer for ASCII panels and aligned tables, with normalization for mappings, dataclasses, enums and filesystem paths.
- Replaced raw object output in application status, model registry/inspection, resource, queue and configuration commands with structured human-readable output.
- Added command-scoped `--json` output to status, model, resource, queue and config commands. Added `--no-color` to leaf commands; current output is plain text and emits no ANSI styling.
- Added renderer and parser regression tests. Execution is deferred to the user's consolidated test session; no local pass is claimed.
- Chat/run streaming, shell presentation, TTY-aware progress, quiet mode, and complete lifecycle-stage feedback remain future CLI work.


## 2026-12-07 — CLI experience added to implementation roadmap

- Recorded the CLI as a first-class product interface alongside the WebUI, with an ASCII-oriented presentation goal and parity across supported backend capabilities.
- Added Priority 9 to ROADMAP.md, covering shared terminal rendering, status/model tables and panels, truthful lifecycle feedback, command/help consistency, interactive-shell behavior, JSON/quiet/no-color modes, TTY-aware output, and a dedicated acceptance pass.
- Set the initial dependency direction: evaluate Rich first while retaining argparse; do not introduce Textual/full-screen TUI for this command-driven phase unless requirements materially change. Keep a standard-library formatter as the fallback if the dependency cost is not justified.
- Updated DEVELOPMENT_STATUS.md to distinguish the already runtime-verified CLI lifecycle behavior from the presentation and automation features that remain unimplemented and unverified.
- No application source code or runtime behavior changed in this documentation milestone.


# Development log

## 2026-12-08 — WebUI application shutdown and model load options

- Replaced the permanently disabled Restart Application control with Close Application.
- Added an authenticated shutdown endpoint and a shutdown event consumed by the standalone API entrypoint. The entrypoint then runs the existing API and manager cleanup sequence; it does not force-kill the process.
- The UI asks for confirmation, reports shutdown progress, and restores the control if the request fails.
- Added API, entrypoint and dashboard regression coverage. Focused API/dashboard tests reported 179 passed with one stale entrypoint mock expectation; after updating the mock for the shutdown wait contract, the entrypoint tests pass (2 passed). JavaScript syntax and diff checks pass.
- Recorded the approved Advanced load options behavior: GPU policy, context size and parallel request slots are temporary per-load overrides for that model's worker lifetime. Blank values inherit global Settings defaults; explicit values do not mutate global Settings or persist in the model registry. Implementation is present; full application browser acceptance remains pending.
- No model was loaded and no GPU operation was performed.


## 2026-12-06 — Right-side Queue workspace

- Added a top-bar Queue control that opens a responsive right-side drawer with backdrop dismissal, close control, Escape handling, and focus return.
- Reused the existing request snapshots, request renderer, and Cancel/Retry/Continue handlers. The drawer prioritizes active requests and includes up to 10 recent terminal requests; full paginated history remains in Monitoring.
- Kept the drawer synchronized with the existing status/request polling cycle. No second queue or new backend API was introduced.
- Added dashboard source regression coverage. On 2026-12-06, the user ran `node --check vramd/web/app.js` and the focused dashboard/API suite: **144 passed**. The user also confirmed the drawer's visual acceptance. No model was loaded and no inference was run.


This is a concise milestone history, not a copy of every exploratory note. Exact current status belongs in DEVELOPMENT_STATUS.md; active work belongs in ROADMAP.md.

## 2026-12-06 — Monitoring request-detail persistence

- Fixed the request-list refresh path that replaced all Monitoring rows and discarded native expanded-detail state.
- The selected detail is now tracked by request ID, restored after each render, and remains the only expanded request when another is selected. Closing it clears the selection.
- Added a dashboard regression test. Local test execution and browser acceptance are pending.

## 2026-12-06 — Backend-derived model-load progress

- Kept the existing Register/Load separation: discovery and registration remain metadata-only; loading remains an explicit managed-worker lifecycle operation.
- Added a lock-independent API progress snapshot so the dashboard can poll while the synchronous load request holds the manager lifecycle lock.
- Added backend-reported stages for queued admission, resource/GPU preparation, worker startup, llama.cpp model readiness, retained-worker WAKE, ready, and failure. No synthetic percentage is presented.
- The Models view now polls the progress endpoint during Load and displays the actual backend stage/message; the final POST response remains authoritative for success/failure.
- Added mock API coverage for polling during an in-flight load and for failure-state reporting, plus dashboard source regression checks. Local test execution and browser acceptance are pending. No model was loaded and no GPU inference was run.

## 2026-12-06 — Assistant Markdown renderer foundation

- Added locally vendored markdown-it 14.3.1 and DOMPurify 3.4.17 with their license texts; no CDN dependency is introduced.
- Added an isolated assistant Markdown renderer with raw HTML and Markdown images disabled, explicit DOMPurify allowlists, safe text fallback, and requestAnimationFrame-coalesced streaming updates.
- Integrated the renderer with completed/restored assistant messages and streamed answer updates while preserving raw Markdown in conversation history. User messages and validated image attachments remain on their existing paths.
- Added parser regression fixtures, a standalone browser security/streaming acceptance fixture, local static-asset serving, and roadmap/status documentation.
- Automated execution and browser acceptance remain pending at this log entry; no model load or GPU inference is required.

## 2026-11-30 — Architecture and feasibility

- Established the separation between persistent model registration, temporary model placement, inference, and OS-managed file/page cache.
- Approved a custom CUDA VMM approach to preserve eligible GPU model weights in pageable system RAM while releasing physical VRAM backing.
- Verified CUDA VMM capability on the GTX 1050 environment and inspected the upstream llama.cpp allocator/model/context lifecycle.

## 2026-12-02 — Initial VMM and lifecycle implementation

- Added a separate per-buffer CUDA VMM allocator for persistent model-weight buffers.
- Added sleep backup, unmap, restore, rollback, and model-level collection of eligible weight buffers.
- Added context destruction/recreation support and began integrating the retained-model server lifecycle.
- Established fail-closed behavior for partial allocation, mapping, rollback, and cleanup failures.

## 2026-12-03 — Resource accounting and recovery

- Expanded retained-wake admission to include model weights plus context/compute resources, configured VRAM/RAM caps, and reserves.
- Added aggregate pageable-RAM backup preflight and host-memory availability checks.
- Added bounded retry classification and full-unload recovery when state is uncertain.
- Added process-shutdown diagnostics and regression coverage for failed cleanup, process-group retention, and manager retry behavior.
- Recorded controlled text-model sleep/wake evidence and continued improving model/projector metadata and memory estimates.

## 2026-12-04 — Projector metadata and lifecycle safety

- Added explicit projector registration/association and metadata compatibility assessment.
- Added a per-load compatibility force override that cannot bypass resource safety.
- Added extensive shutdown, failed-start, unregister, and manager rollback regression coverage.
- Verified the focused lifecycle/manager suite and recorded a full Python suite baseline of 124 tests at that point.

## 2026-12-05 — Private worker IPC

- Replaced managed worker HTTP control with a private inherited-descriptor AF_UNIX protocol.
- Added a versioned, length-prefixed JSON command channel and an independent request-ID cancellation channel.
- Added the C++ server IPC dispatcher and worker startup readiness event.
- Built the custom CUDA llama-server and recorded a Qwen2.5-0.5B text inference/SLEEP/WAKE/shutdown smoke test.
- The text model remained in the same worker across sleep/wake; graceful shutdown reaped the process group and released GPU memory.

## 2026-12-05 — Configuration, queue, and dashboard

- Added allowlisted session-only runtime configuration updates.
- Added queue-worker health diagnostics, request details, cancellation, retry, and newest-first request-history pagination.
- The recorded full Python suite reached 336 passing tests before the later SSE/image-input feature slice; earlier milestones recorded 161, 169, and 175 passes.
- The request-history pagination milestone recorded 26 focused API tests passing and 175 total Python tests passing, plus Node syntax, Python compileall, and dashboard ID checks.
- Added model inspection/resource estimate views, projector association visibility, and clearer load/wake/switch/unload actions.

## 2026-12-05 — Unified multimodal SLEEP/WAKE

- Implemented ordered MTMD teardown before main-model sleep and MTMD reconstruction after main-model wake.
- Projector/MTMD weights are released on sleep and reloaded from the original mmproj file on wake; they are not yet custom-VMM-backed.
- The custom CUDA server built and test-server-component passed at the recorded verification commit.
- A Qwen3.5 4B + BF16 mmproj hardware run observed SLEEP VRAM reclamation and WAKE allocation restoration, but image inference did not complete successfully after WAKE. The WSL GPU-PV/DXG interface then became unhealthy. This remains partial evidence, not acceptance.

## 2026-12-05 — CUDA pool isolation and supplementary MMProj estimate

- Added GGML_CUDA_NO_POOL_VMM to select the legacy temporary CUDA pool without disabling custom model-weight VMM.
- The production CUDA allocator and custom VMM translation units compiled with the option; the VMM fault test linked but could not execute due to uninterruptible DXG I/O. A complete server relink and hardware validation remain pending.
- Added estimate-only MMProj per-device output to llama-fit-params and Python parsing of aggregate projector totals. Focused tests and the current estimate-only invocation remain pending.

## 2026-12-05 — Text streaming and image input

- Added OpenAI-style SSE for text completion/chat routes, browser incremental rendering, and cooperative cancellation.
- Added bounded base64 JPEG/PNG/WebP image input to non-streaming chat API and browser file attachments.
- Image bytes are staged in private temporary files and excluded from scheduler history; browser data URLs remain in page memory only.
- Image-bearing chat remains non-streaming. Audio/video, remote image URLs, image streaming, and image-history restoration remain unsupported.
- Mock tests and browser/runtime validation for this final feature slice were authored/deferred; do not claim them passed.

## Documentation recovery — 2026-12-05

- Compared the current GitHub branch heads with the Commander checkouts.
- Remote betterVRAMd was at 43b9628 and remote llama.cpp at bbf374e. The local Commander checkouts were older (b14ebdd and 34bb3f0 respectively); betterVRAMd also had uncommitted source/config/documentation changes.
- The older local trees were not pulled, reset, or overwritten. The remote branch and its implementation were used as the committed baseline; local changes remain a separate reconciliation item.
- This new documentation set separates betterVRAMd architecture/status/workflow/roadmap/history from llama.cpp VMM architecture/status/history. FUTURE_IDEAS.md remains cross-project.


## 2026-12-05 — User-reported full-GPU workflow and dashboard follow-up (local working tree)

- The user reported successfully loading and using both tested models with full-GPU configuration and confirmed that chat inference worked.
- The user also reported one response that appeared to contain only reasoning/thinking content, possibly after the context grew too large, and observed that the multimodal projector did not appear to load. These are user-reported observations, not independently verified acceptance results.
- The local Commander working tree contains follow-up UI changes for Inspect/Estimate progress and inline errors, explicit projector visibility, model lifecycle action labels/confirmations, and worker launch logging of the model/mmproj paths.
- The same local tree changes the API default to enabled. The committed remote TOML default remains disabled until this is explicitly reconciled.
- These changes are still uncommitted on local HEAD b14ebdd and were not copied into the remote implementation or tested in this documentation pass.

## 2026-12-05 — Architecture and configuration documentation recovery

- Expanded the canonical architecture with the system component/data-flow view, memory-domain distinctions, startup/shutdown behavior, and the complete manager-initiated SLEEP 2.0 / WAKE contract.
- Added a source-tree reference and a full configuration reference based on the committed TOML and Pydantic configuration model.
- Updated the workflow so future code/config changes must update the owning canonical document.
- Legacy-file archival remains deferred until the local uncommitted document changes are preserved and reconciled with the current remote branch.


## 2026-12-05 — Legacy documentation archived

- Created \`docs/legacy/\` and copied all seven former root-level \`PROJECT_*.txt\` files into it.
- Verified the archived files were retrievable, then removed the root-level copies from the remote feature branch.
- Updated both README indexes so the maintained docs are the sole source of truth.
- The Commander checkout remains on its older local HEAD with uncommitted changes; its local copies were deliberately left untouched. A safe local branch synchronization remains on the roadmap.


## 2026-12-05 — Safe local synchronization and dashboard diagnostics

- Fast-forwarded the local betterVRAMd `vmm-sleep-wake` checkout from `b14ebdd` to the remote documentation/archive history at `e29911b`.
- Preserved all eight pre-sync local modifications in a named Git stash and a patch file under `/tmp`; no reset, clean, force-checkout, or destructive rebase was used.
- The local legacy-document additions were reconciled into canonical docs, and the archived root-document migration is now present in the local checkout.
- Ported model/mmproj paths into worker startup logging and added Inspect/Estimate progress labels, inline error panels, and result-panel scrolling to the current dashboard.
- Added a static dashboard regression test. It is authored but unrun; browser validation remains pending.
- The local API-enabled setting remains a local-only override; the committed default remains disabled.
- No tests, builds, model loads, inference, or GPU operations were run.


## 2026-12-05 — Supplementary estimator failure-path coverage

- Expanded the betterVRAMd llama-fit-params estimator mocks to cover unavailable helper/model inputs, subprocess timeout, process-start failure, nonzero helper exit, and the bounded estimate-only invocation arguments.
- The tests are authored but deliberately unrun. No llama-fit-params build, estimate invocation, model load, or GPU activity occurred.


## 2026-12-05 — Request-scoped SSE disconnect cancellation

- Static call-path review found that an SSE disconnect used the manager's global active-request cancellation hook. A client disconnecting before its own inference began could therefore cancel an unrelated request that currently owned the worker.
- Added a manager callback that reports the exact submitted request ID to the caller.
- SSE disconnect now cancels only the request ID owned by that stream, including the case where the client disconnects while waiting for the manager operation lock.
- Added manager regression coverage and replaced the API's source-text guard with an end-to-end mock socket test: disconnecting an SSE client while the manager is still waiting to report that stream's request ID must cancel only the subsequently reported request, never the manager's global active request. Tests were authored but not run; no model, build, or GPU activity occurred.


## 2026-12-05 — Inference cancellation clarification and thinking-channel task

- Confirmed active inference cancellation is already implemented: queued/preparing/generating requests can be cancelled from chat; active cancellation uses the worker's independent request-ID control channel and does not kill the worker or unload the model.
- Confirmed SSE disconnect cancellation is request-scoped, so a stream disconnect cannot cancel another request.
- Recorded remaining acceptance work: browser cancellation validation and live CUDA cancellation verification.
- Added an approved roadmap task for explicit model-provided thinking/reasoning channel support, separate from final-answer output in chat. The task covers preserving channel metadata end-to-end, collapsible UI rendering, history persistence, API exposure policy, cancellation during thinking, and mock coverage.
- The task explicitly does not imply access to hidden internal reasoning; only a channel explicitly emitted by the model/template may be displayed.


## 2026-12-05 — Thinking mode user control addendum

- Expanded Priority 6 to include a user-controlled Thinking toggle for models/templates that genuinely support switching reasoning mode on and off.
- The toggle must be capability-aware and pass the selected mode through the full request path; it must not merely hide or reveal reasoning text in the browser.
- Added requirements for capability detection, default/persisted preference, enabled/disabled request mapping, unsupported-model behavior, and corresponding mock tests.
- Thinking output remains limited to an explicit model/template reasoning channel; hidden internal reasoning is not exposed.


## 2026-12-05 — Priority 1 mock validation completed

- Safely fast-forwarded the Commander checkout from `9d59f89` to `c82736d`; the local `config/default.toml` API-enabled override remains uncommitted and unchanged. The existing pre-sync stash and patch backup were left intact.
- Ran the focused API, media, manager lifecycle, worker IPC, CLI streaming, and dashboard suite: 169 passed.
- Ran the full betterVRAMd Python suite: 366 passed.
- Ran the Node SSE parser tests and all 5 request-history tests; both passed. Python compileall and JavaScript syntax checks for the app, SSE parser, and request-history helper passed.
- Corrected stale API test expectations to match supported text/image content parts, the current SSE chat flow, current queue-priority UI behavior, and the HTTP protocol response. Fixed the raw socket regression's CRLF framing so it actually exercises the pre-registration disconnect race.
- No model was loaded; no inference, build, or GPU operation was performed. Browser interaction and live CUDA cancellation remain unverified.


## 2026-12-05 — Priority 2 supplementary MMProj estimate validated

- Safely fast-forwarded the clean Commander llama.cpp checkout to the fork's current implementation/documentation baseline, then pushed the CPU-only estimate fix as `1c6ef85af36af413924164c5108f0b2a2f93589e`.
- Built `llama-fit-params` with CUDA 12.6 / SM 6.1.
- Ran Qwen3.5-4B + matching BF16 mmproj estimate-only commands at 8 and zero GPU layers; the Python estimator consumed both outputs.
- Fixed a null CPU backend-device key in MTMD estimate output and enabled the worker-matching `--no-kv-unified` argument for fit-params.
- Verified that zero GPU layers moves MMProj to Host, while main-model CUDA compute memory remains in the estimate. Missing projector rows remain unknown, not zero.
- All 13 estimator mock tests passed. No server, model weights, or inference were started.


## 2026-12-05 — Browser smoke testing and SSE asset route fix

- Started the standalone API service with the user's existing local `api.enabled = true` preference and exercised the dashboard in headless Chrome 158; no model was loaded.
- The first browser load exposed that `/assets/streaming.js` was present in the static asset map but missing from the GET allowlist. Added the route and a regression test that checks the HTML reference and served helper content; pushed as `b0fe081`.
- Repeated the browser load: the page reported API connected, both registered models rendered, and style.css, request-history.js, streaming.js, and app.js all returned HTTP 200.
- Verified Inspect and Estimate progress labels and populated result panels against the real API; the supplementary estimate completed without model weight allocation.
- Verified local image selection, preview and removal. With synthetic fetch responses, confirmed mixed text/image ordering and image-only messages use the non-streaming path.
- With a synthetic SSE response, verified incremental token display, Cancel visibility, partial output retention, cancellation notice, and control restoration. This did not contact the inference worker.
- Re-ran the focused suite: 170 passed. Re-ran the full Python suite: 367 passed. Node streaming parser tests, all 5 request-history tests, JavaScript syntax checks, and Python compileall passed.
- Live model inference, active worker cancellation, and GPU image inference remain untested.

## 2026-12-05 — Priority 6 reasoning channels and Thinking toggle implementation

### llama.cpp

- Added chat-template capability fields that distinguish an explicit reasoning channel from a per-request toggle that changes the actual rendered prompt.
- Capability probing fails closed and is cached at chat-template initialization; /props exposes both fields.
- Added private worker IPC command props, allowing betterVRAMd to read cached capabilities while the worker is sleeping without waking model weights.
- Added chat-template tests for switchable thinking, fixed-mode reasoning, and templates with no reasoning channel.

### betterVRAMd

- Added validated, persistent per-model chat capability metadata and exposed it through the model listing API.
- Manager refreshes capabilities after a worker becomes ready and refuses explicit Thinking requests when the selected template cannot switch modes.
- Added optional thinking request state through scheduler, manager, retry, and backend. Explicit modes use llama.cpp's native chat-completion route and chat_template_kwargs.enable_thinking; the same setting is applied during context token counting.
- Added a separate reasoning-channel capability path for templates that emit reasoning but cannot toggle it. Such models use native chat parsing but do not expose a non-functional toggle.
- Preserved reasoning and final-answer deltas independently through manager callbacks and HTTP SSE. The browser has a per-model preference, defaults to Thinking off, and renders only explicit reasoning_content in a collapsible section.
- Non-streaming API responses expose message.reasoning_content; streaming responses use delta.reasoning_content. Request results retain reasoning_text, including partial output on cancellation/failure, and browser request history can restore interrupted conversations.
- Added mock coverage for capability parsing/persistence, request validation and propagation, reasoning-only/answer-only output, SSE chunk boundaries, malformed events, literal/unclosed think markers, channel separation, cancellation partials, API exposure, browser control wiring, and interrupted history restoration.
- All new Priority 6 tests are authored but deliberately unrun. No local Commander, build, model, inference, or GPU validation was performed for this slice.

## 2026-12-05 — Reasoning channel safety and interrupted output retention

- Kept reasoning-channel capability distinct from switchability: a fixed-mode template still uses native chat parsing to separate explicit reasoning, while the Thinking control remains hidden.
- Added strict backend validation so a per-request mode cannot be requested without explicit reasoning-channel support. The manager rejects known unsupported models before loading; if capability is first discovered after worker startup, it sleeps the healthy worker rather than unnecessarily unloading it.
- Captured partial answer and reasoning deltas during streaming. Scheduler cancellation and failure snapshots now retain partial InferenceResult values, and browser request history can restore cancelled/failed conversations with interruption labels.
- Added regression coverage for unsupported toggle rejection, safe sleep, reasoning-only/answer-only output, split SSE chunks, malformed SSE, literal/unclosed think markers, partial cancellation/failure results, and history restoration. These tests are authored but not executed.


## 2026-12-06 — Thinking capability automated validation

- Safely fast-forwarded the Commander betterVRAMd and llama.cpp checkouts to their current feature-branch heads, preserving the local API-enabled preference and the pre-sync stash/patch backup.
- Corrected stale test expectations for request payload construction, capability refresh after load, per-request Thinking propagation, and restoration of partial failed chat output.
- Corrected the synthetic chat-template fixtures to render `reasoning_content`, so capability detection tests exercise the same field the production parser consumes. No production capability-detection change was required.
- Full betterVRAMd Python suite: 410 passed. Node request-history/SSE suite: 11 passed. Python compileall and dashboard JavaScript syntax checks passed.
- Custom CUDA llama-server built with CUDA 12.6 / SM 6.1; the llama.cpp chat-template capability target passed switchable, fixed-mode, and non-reasoning cases.
- Browser preference acceptance and live-model behavior remain pending; no model was loaded and no inference or GPU acceptance was attempted.


## 2026-12-06 — Thinking dashboard regression guard follow-up

- Strengthened the existing dashboard Thinking test to guard per-model localStorage loading/saving, capability gating, and propagation of the selected Thinking value into chat requests.
- Ran the focused dashboard feedback tests on Commander: **3 passed**.
- Attempted a no-model browser acceptance run using the available Puppeteer package, but its configured Chrome 158 binary was absent from the Puppeteer cache. No browser acceptance result is claimed; the model-free browser check remains pending until a browser executable is available.
- No model was loaded, no inference was run, and no GPU operation was performed.


## 2026-12-06 — Thinking dashboard headless browser acceptance

- Reused the system Chrome executable through WSL after the Puppeteer-managed Chrome cache was found to be empty; the headless browser successfully executed the dashboard.
- Served the actual dashboard HTML and JavaScript with a mock API and a synthetic non-streaming chat response.
- Verified capability gating for switchable, fixed-reasoning, and non-reasoning models; Thinking defaults off; per-model preferences remain isolated and survive a page reload.
- Verified the selected model and `thinking: true` are sent in the chat request, explicit `reasoning_content` renders separately from the final answer, and no model-load endpoint is called.
- This is browser/UI and request-construction acceptance only. No model was loaded, no inference was run, and no GPU operation was performed.


## 2026-12-06 — Projector and request-history dashboard regression guards

- Added source-level regression coverage for projector association controls: worker/mapping state gating, prompt cancellation, clearing via `null`, PATCH request construction, and success feedback.
- Added regression guards for serialized model actions and request-history pagination: concurrent-load prevention, offset advancement by the number of returned rows, and `has_more` visibility.
- Targeted dashboard/API/projector Python suite: **104 passed**; dashboard feedback suite after the new guards: **4 passed**.
- Node request-history suite: **9 passed**. Dashboard and request-history JavaScript syntax checks passed.
- No model was loaded, no inference was run, and no GPU operation was performed.
- GitHub implementation commit: `e52a230`.


## 2026-12-06 — Stable request-history pagination ordering

- Aligned the API request-history sort with the browser's ordering contract: descending `created_at`, then descending `request_id` for timestamp ties.
- Added an API regression test that checks both pages of a tied-timestamp result set, ensuring deterministic page boundaries.
- Commander pull and targeted API pagination tests: **7 passed, 90 deselected**.
- No model was loaded, no inference was run, and no GPU operation was performed.
- Implementation commits: `1e93e73` (API ordering) and `6bad73c` (regression test).


## 2026-12-06 — Projector editing and request-history browser acceptance

- Headless system Chrome exercised the real dashboard HTML and JavaScript against a stateful mock API.
- Verified projector association set, clear-to-null, and prompt cancellation; each action completed its serialized refresh cycle before the next action.
- Verified request history loads 50 initial records and 5 older records, requests offset 50, preserves descending order without duplicates, and hides Load older after the final page.
- Full API server test module: **97 passed**. Browser mock acceptance passed. No model was loaded, no inference was run, and no GPU operation was performed.
- API ordering and tie-breaker commits: `1e93e73` and `6bad73c`; test evidence log commit follows.


## 2026-12-06 — Dashboard mock lifecycle action acceptance

- Extended the headless Chrome mock-API test to invoke Load model and Unload model through the real dashboard controls.
- Verified the mock loaded state disables projector editing and exposes Unload; the mock unloaded state restores projector availability.
- Combined browser check passed for projector set/clear/cancel, 50 + 5 request-history pagination, and mock load/unload transitions.
- This validates dashboard controls and request construction only. It does not validate real worker startup, model loading, wake/switch/recovery, or inference; no model or GPU was used.


## 2026-12-06 — Cached-mapping projector control guard

- Backend lifecycle review confirmed projector association changes are rejected while a model remains in the RAM mapping cache, even when no active worker is reported.
- Updated the dashboard disabled-state guard to include `model.cached` and `model.worker_retained`, matching the lifecycle safety contract.
- Added a dashboard regression assertion and verified in headless Chrome that a cached-only model with no active worker still has projector editing disabled.
- Dashboard feedback tests: **4 passed**; browser mock acceptance passed for cached-mapping gating, projector set/clear/cancel, and request-history pagination. No model was loaded, no inference was run, and no GPU operation was performed.
- Implementation commits: `5b56a33` and `f4ed9bd`.


## 2026-12-06 — Current implementation and documentation reconciliation

- Reconciled the active roadmap and development status against the latest `vmm-sleep-wake` implementation, including projector-control guards, request-history ordering/pagination, and headless Chrome mock acceptance.
- Recorded betterVRAMd source baseline `f4ed9bd` and retained llama.cpp source baseline `e21f560`; the custom fork's chat-template validation documentation is recorded at `cab85e9`.
- Corrected the project status: the per-model worker pool with one awake model and retained sleeping workers is implemented; Thinking, projector controls, and request-history pagination have browser mock acceptance; live model/template and multimodal hardware acceptance remain outstanding.
- Distinguished the 410-test full-suite result from later targeted tests; a full-suite rerun on `f4ed9bd` is not claimed.
- Deprecated legacy documents were excluded from the review. No source code, configuration, local checkout, model, or GPU state was changed; this documentation-only reconciliation did not run tests or builds.


## 2026-12-06 — Live text, Thinking, queue, and multimodal acceptance

- Fixed a live queue-admission defect: request submission previously waited on the manager operation lock held throughout inference. Added a dedicated request-admission lock and request-ID-specific scheduler claiming for synchronous `run`, preserving queue admission while protecting direct-run ordering.
- Added regression coverage for concurrent submission, stopped-manager rejection, and synchronous request-ID claiming.
- betterVRAMd branch `fix/concurrent-queue-submission`, source baseline `bb2d8bc`; Python full suite **419 passed**, Node request-history/SSE suites **11 passed**, compileall, JavaScript syntax checks, and diff checks passed.
- Live Qwen3.5-4B Q4_K_M managed inference passed. Headless Chrome against the real API/model observed incremental text output and separate Thinking/final channels; request-history Continue restored the conversation and reasoning after page reload.
- Live queued cancellation, active-generation cancellation, request-scoped SSE disconnect cancellation, and cancellation during Thinking passed. The active worker remained alive and returned to sleeping state.
- Live non-streaming Thinking returned a separate final answer and reasoning field. A non-streaming queued-request cancellation did not retain partial reasoning; this limitation is recorded in DEVELOPMENT_STATUS.md.
- Live multimodal acceptance now succeeds on the Qwen3.5-4B Q4_K_M + matching BF16 mmproj pair: image inference passed after fresh load and after repeated SLEEP 2.0 / WAKE cycles. The worker log records projector reload from mmproj on WAKE.
- Explicit unload stopped the worker process group and returned device-wide VRAM to 0 MiB. With 15 GPU layers, observed device-wide use was approximately 2,477 MiB awake and 45 MiB sleeping.
- The runtime session used `max_vram_mb=3000` and `memory_reserve_mb=512`; this was not persisted to config files. The user's existing local `config/default.toml` modification was preserved.
- Remaining Priority 2 work: controlled insufficient-VRAM projector reconstruction/quarantine/recovery and separate MTMD allocation accounting. Priority 3 CUDA temporary-pool validation remains separate.
- A controlled low-budget multimodal request (1,800 MiB max VRAM / 2,048 MiB RAM reserve) was rejected with HTTP 409 before worker startup; device memory remained 0 MiB. Restoring the session budget to 3,000/512 allowed the same image request to succeed. This verifies preflight fail-closed/recovery, not a projector reconstruction quarantine path.

### Queue-admission fix consolidated — 2026-12-06

- The request-admission lock, request-ID-specific synchronous dispatch, and regression tests were squash-merged from PR #5 into the authorized `vmm-sleep-wake` branch.
- Consolidation commit: `84cde6a3429c7c2429a2aed564b5325b9a2d1a68`. Future implementation should continue directly on `vmm-sleep-wake`; no new working branch is required.


## 2026-12-06 — Local-first WebUI direction approved

- Promoted Future Ideas section 8 into approved betterVRAMd project scope and added the phased initiative to the active roadmap and architecture.
- The target is a single-user local AI workspace with Chat, Models, Monitoring, Settings, a compact global status/queue summary, and later Library and permissioned Tools/Plugins areas.
- Delivery is explicitly phased: application shell/navigation first; conversation persistence second; local file library third; permissioned tool execution fourth; accessibility and polish thereafter.
- Clarified that scheduler request history is not a conversation store, file upload is not retrieval, and a tools/plugins UI is not evidence of executable integrations.
- No source code or runtime behavior changed in this documentation decision. No tests, builds, model loads, inference, or GPU activity were performed.


## 2026-12-06 — WebUI application shell implementation

- Reorganized the existing dashboard into Chat, Models, Monitoring, and Settings views without removing the existing chat, model-management, resource, queue, configuration, or API-token controls.
- Added client-side view switching, active-navigation accessibility state, remembered last-view preference, and responsive navigation styling. View switching hides rather than recreates panels, preserving in-progress DOM state when moving between views.
- Added a focused Python source-regression test for view coverage and retention of the existing control surfaces.
- Implementation commits: `a0e522b` (HTML), `d7d635f` (navigation behavior), `5b59627` (styles), and `cec2310` (regression test).
- Source implementation is committed on `vmm-sleep-wake`; the new test and browser acceptance have not been run because Desktop Commander is unavailable. No model was loaded, no inference was run, and no GPU operation occurred.

## 2026-12-06 — Chat-first WebUI direction refined

- Replaced the equal-weight dashboard navigation direction with a chat-first local workspace: persistent left sidebar, Chat as the default/main content area, and management destinations occupying the main workspace temporarily.
- Confirmed the product tagline “Model Operations, without the guesswork.” remains in the persistent top bar alongside concise API, application, active-model/lifecycle, and queue status.
- Defined sidebar structure: New chat; History reserved for saved conversations; current conversation indication when stable conversation identity exists; Models, Monitoring, Tools/Plugins, Library, and Settings.
- Explicitly prohibited presenting scheduler/request diagnostics as conversation history. Until conversation persistence exists, New chat uses the current in-memory reset and History must show an honest empty/coming-soon state.
- Updated Priority 5 implementation order and phase-1 acceptance. Tools/Plugins and Library remain future destinations/placeholders, not claims of implemented execution or retrieval.
- Documentation decision only at this point; source implementation and validation are recorded separately. No model was loaded, no inference was run, and no GPU operation occurred.

## 2026-12-06 — Chat-first WebUI shell implementation

- Replaced the horizontal dashboard navigation with a persistent left sidebar containing New chat, an honest not-yet-available saved-history area, Current chat, Models, Monitoring, Tools/Plugins, Library, and Settings.
- Made Chat the default primary workspace. Existing Models, Monitoring, and Settings content remains available as temporary main-workspace destinations; Tools/Plugins and Library display explicit future-state descriptions.
- Moved “Model Operations, without the guesswork.” into the top bar and placed API connectivity, application state/version, active model/lifecycle state, and queue summary alongside it.
- Added a guarded New chat action using the existing in-memory reset, desktop sidebar collapse, and a mobile navigation drawer. Existing chat/model/monitoring/settings controls remain in the document.
- Added a focused source-regression test. Static GitHub source inspection found no duplicate HTML IDs, matching navigation targets and panels, balanced section/main/div tags, and preserved key control IDs.
- The focused Python test and browser acceptance have not been run; Commander was unavailable for this source-only implementation. No model was loaded, no inference was run, and no GPU operation occurred.
- Implementation commits: ae81d9e (HTML), 7b6b3f2 (navigation behavior), 4084c34 (styles), and ab7e80d (regression test).
- Follow-up commits: b4a0451 (place the current in-memory chat under History), 422d0b8 (history entry styling), and 77c3330 (history placement regression assertions).
- Accessibility follow-up: 7205e70 initializes the mobile drawer's aria-expanded state correctly; 5ff3289 adds a regression assertion.

## 2026-12-06 — Chat composer, settings, and model discovery refinement approved

- Approved moving Thinking into the prompt composer control row while retaining model-capability gating.
- Approved a compact Tools menu in the composer, with an explicit unavailable state until permissioned tool execution exists.
- Approved vertically stacked Settings rows with concise purpose/effect descriptions and clear session-only scope.
- Approved default GGUF discovery from the configured model_directory, plus explicit alternate-directory scanning and selectable registration results. Manual full-path entry remains an advanced fallback.
- Defined the backend boundary: scan only an explicitly selected/configured directory, return supported GGUF metadata, exclude mmproj files as standalone models, and never register/load during scanning.
- Additional discovery-path persistence and changing model_directory require a deliberate persistent configuration contract; the runtime-session settings endpoint must not silently write config files.
- Documentation decision recorded; source implementation follows separately.

## 2026-12-06 — Composer, settings, and model discovery refinement implemented

- Moved the existing model-capability-gated Thinking checkbox into the prompt composer controls.
- Added a compact Tools menu with an explicit unavailable state; it does not pretend executable tool integrations exist.
- Replaced the Settings grid with vertically grouped explanatory rows while preserving existing setting IDs, validation, runtime lock behavior, and session-only scope.
- Added backend GGUF discovery: configured model_directory is the default; an explicitly entered alternate directory can also be scanned. The registry validates directory paths, excludes projector GGUFs from standalone model results, and filters symlinked GGUF entries whose resolved parent escapes the selected directory.
- Added manager/API discovery metadata (filename, full path, size, associated projector, registration state and ambiguous-projector warning). Scanning does not register or load models; the user explicitly selects Register. Manual full-path registration remains available under Advanced.
- The Models view scans the configured directory on initial load, permits rescanning an entered directory, and registers only the selected candidate. Ambiguous projector matches are surfaced and require the manual registration path.
- Added focused tests for API directory handling/no registration side effect, registry explicit-directory scanning, invalid and missing paths, and dashboard layout. Tests have not been run; browser acceptance remains pending because Desktop Commander is unavailable. No model was loaded, no inference was run, and no GPU operation occurred.
- Implementation commits: 011aebb (HTML), 4749d5b (CSS), e5c854c (registry discovery), a8c088c (manager discovery), f468892 (API route), fe7ba10 (API test), 8a19454 (discovery UI behavior), 3da5c10 (registry test), cafa649 (initial scan), 5d8aea0 (hidden-state styling), 7bbf7e9 (projector ambiguity), 7670438 (ambiguity UI), 27364f0 (default directory handling), 363ea5d (validation error), 160cd0b (API side-effect assertion), and 8706339 (registry validation assertion), c4730c7 (discovery iteration cleanup), and 1fe39b5 (available-model summary).

## 2026-12-06 — Configurable estimate margin and transparent VRAM policy

- Exposed the betterVRAMd estimator safety multiplier as a validated session runtime setting, retaining the 1.15 default and allowing 1.0 for an uninflated estimate. The setting is propagated to the shared estimator used by model placement.
- Kept the configured VRAM cap, minimum-free reserve, and runtime-overhead reserve independent and user-controlled. Settings now display the live budget calculation and effective safe allocation budget; hardware, driver, allocator, model-placement, and actual runtime constraints remain in force.
- GPU placement rejection and automatic CPU fallback now include estimated RAM/VRAM requirements compared with the effective budget when a measurable resource limit explains the decision.
- Corrected numeric input steps to reflect the actual schema instead of imposing arbitrary increments.
- Added explicit pending/applying/applied/failed feedback for Settings Apply and stated that changes are session-only and affect future model loads; no TOML persistence was introduced.
- Added focused estimator, manager, API, and dashboard regression coverage. Local execution and browser acceptance are pending. No model was loaded and no GPU inference was performed.


## 2026-12-06 — Model-load terminal progress indicator fix

- Traced the “The model worker is ready” message with a persistent processing spinner to the dashboard's shared `.chat-progress` class. That class always renders an animated spinner, even when the API progress snapshot is already terminal (`completed/ready`).
- Changed the progress renderer so successful completion is displayed as a static ready result, failure as a static error, and only active lifecycle stages retain the spinner.
- Added a dashboard source-regression test for terminal-state styling.
- Commits: `402cfe9` and `43db9d4`. Local validation and browser acceptance remain pending. No model was loaded and no inference/GPU operation was performed.


## 2026-12-06 — Model action feedback scrolling

- Added smooth scrolling to action-generated feedback so users are taken to the message rather than having to search below the registered-model list.
- Load, inspect, and estimate bring the model-details panel into view when progress/results are rendered. Other model actions bring the global status notice into view after completion or failure.
- Kept the behavior independent of the current layout so it remains useful when model actions are moved into submenus.
- Commits: `d28d6e4` and `6461234`. Local validation and browser acceptance pending.


### Chat composer refinement — implementation — 2026-12-06

- Moved model selection from the top of the Chat panel into the bottom composer toolbar beside Thinking and Tools.
- Kept Thinking visible for every model. It is enabled only when the selected/default model advertises both reasoning-channel and per-request toggle support; otherwise it is disabled with a concise explanation. Per-model preference persistence is unchanged.
- Enter submits the form; Shift+Enter remains a newline. IME composition is respected so Enter used to confirm composed text does not submit prematurely.
- Expanded the prompt editor height range and retained a flexible input column with a fixed-width Send control. Composer controls wrap on narrow screens.
- Added source regression coverage. Local tests, JavaScript syntax, and browser acceptance are pending; no model load or inference is required.


## 2026-12-06 — Chat composer auto-grow and compact Send follow-up

- Updated the prompt textarea to grow automatically as content is entered, up to 220px, then use internal scrolling; clearing the prompt after submission resets it to its minimum height.
- Removed manual resize handles to keep layout predictable.
- Changed the Send control to a compact fixed 76px by 40px control, top-aligned independently of textarea height; the in-progress label is shortened to avoid widening it.
- Ensured composer controls continue wrapping on narrow layouts.
- Added source regression assertions for automatic resizing, fixed Send sizing, and the one-row initial textarea.
- The user browser-accepted model/Thinking placement and Enter/Shift+Enter behavior, and reported the prompt/Send sizing issue. Follow-up local tests, JS syntax, and browser acceptance remain pending. No model load or inference is required.


## 2026-12-06 — Global top-bar lifecycle controls

- Added distinct Application and Active mode columns to the persistent top bar, with their own status values and action positions; API connectivity and queue summary remain visible.
- Added a confirmed Unload action for the active model using the existing model-unload API. It preserves registration, hides when no model is active, and is disabled while queued/running requests exist or another model action is in progress.
- Kept Restart Application disabled with an explicit explanation because the current app has no process-supervisor/restart contract. A browser reload or manager-only restart would not safely restart the application process.
- Added source regression coverage. Local tests, JavaScript syntax, and browser acceptance are pending. No model was loaded, no inference was run, and no GPU operation occurred.


## 2026-12-06 — SQLite conversation database foundation

- Agreed architecture: database implementation lives under `vramd/db/`; persistent database and attachment data live outside the source checkout under `~/.local/share/vramd/` by default.
- Added a versioned SQLite schema and a manager-owned lazy database service, separate from scheduler request history and model registry.
- Added transactional conversation CRUD, ordered message append, optional request association, pagination, and client-message idempotency.
- Structured message content is JSON-backed. Image URLs and filesystem paths are rejected unless represented by managed attachment references so temporary request files and large encoded images are not silently retained. Managed binary attachments remain a separate implementation stage.
- Added configurable `conversation_database_file` with default `~/.local/share/vramd/conversations.sqlite3`, plus configuration documentation.
- Added focused storage tests. Local validation is pending; no model load, inference or GPU operation was required.


## 2026-12-06 — Managed conversation image attachment storage

- Added `vramd/db/attachments.py`, a manager-owned lazy attachment store using the existing validated image-input contract (JPEG, PNG and WebP; 8 MiB per image).
- Added SQLite schema version 2 with conversation-scoped attachment metadata and a non-destructive migration from schema version 1.
- Attachment files use generated opaque IDs, private directory/file permissions, atomic writes, bounded reads, SHA-256 integrity verification, and no client-supplied filenames or persisted base64 data URLs.
- Message insertion validates that attachment references exist and belong to the same conversation. The attachment service exposes single-file deletion and conversation deletion with associated file cleanup.
- User validation on 2026-12-06: database + attachment suites **33 passed**; `compileall` and configuration validation passed. No model load, inference or GPU operation was required.

## 2026-12-06 — Initial persistent conversation API

- Added endpoints under the existing API authentication policy for paginated listing, retrieval, creation, title updates, deletion, and idempotent user-message append. Conversation deletion uses `AttachmentStore` so associated files are cleaned up.
- User validation on 2026-12-06: database + attachment suites **33 passed**; combined CRUD API and existing API server suite **163 passed**; Python compileall passed.

## 2026-12-06 — Persistent text-turn submission and outcome capture

- Added `POST /v1/conversations/{id}/turns` for text-only conversation turns. The user message is committed before scheduler submission, and its durable message ID is linked to the independent scheduler request ID.
- Client-generated message IDs make retries idempotent. Reusing an ID with different content returns a conflict rather than silently reusing the earlier turn.
- The API queue worker now writes the terminal assistant result to the conversation after execution. Failed and cancelled requests are retained as structured assistant outcome records, including any partial text/reasoning available from the scheduler result.
- Added a manager submission hook that persists the scheduler request association while holding the same lock used by queue claiming. A failed association cancels the queued request before execution, closing a race where the worker could otherwise finish before the conversation link existed.
- Added focused tests for durable submission, duplicate retries, conflicting client IDs, terminal assistant persistence, and atomic queue-admission association. These latest changes await local validation.
- Scope limitation: this first turn endpoint accepts text-only history. Managed attachment HTTP transport and multimodal conversation turns remain separate work. In-flight turn reconciliation after an application crash/restart is not yet implemented. No model load, inference or GPU operation is required for the focused tests.


## 2026-12-06 — Conversation API and text-turn pipeline validation

- The user pulled commit `90f6ca2` and ran the conversation database, managed attachment, conversation API, manager queue submission, and API server suites together.
- Result: **173 passed in 67.86s**. Python `compileall` completed successfully and `vramd config validate` reported a valid configuration.
- This validates conversation CRUD, idempotent message append, text-turn submission, request/message association before queue claim, and terminal assistant outcome persistence under the covered tests.
- Crash/restart reconciliation, managed attachment HTTP transport, multimodal conversation turns, and Chat/sidebar integration remain outstanding. No model was loaded, no inference was run, and no GPU operation occurred.


## 2026-12-06 — Conversation turn restart reconciliation implemented

- Added a database query for submitted user turns that do not yet have a persisted assistant outcome.
- API startup now reconciles these turns against the manager's in-memory scheduler snapshot: queued/running requests remain pending, terminal requests have their assistant result persisted, and requests absent after restart receive a durable `interrupted` outcome.
- Added mock API regression coverage for orphaned, still-queued, and already-completed requests. Local validation is pending.
- This is metadata/state recovery only; it does not automatically resubmit inference or load a model. No model was loaded, no inference was run, and no GPU operation occurred.


## 2026-12-06 — Fix API startup when conversation storage is unavailable

- Follow-up to restart reconciliation: API startup now treats conversation persistence as optional and skips reconciliation when the manager does not expose `conversation_database`.
- This preserves compatibility with lightweight managers and integrations that use the HTTP API without persistent conversation storage.
- Regression was identified from the user's local `test_api_server.py` run; the fix is committed but awaits local revalidation.


## 2026-12-06 — Conversation turn restart reconciliation validated

- The user pulled the compatibility fix for API startup when a lightweight manager has no persistent conversation database.
- Focused validation: `tests/test_api_server.py` + `tests/test_conversation_api.py` — **138 passed in 67.68s**.
- Combined conversation/database/attachment/API/queue/API-server validation — **176 passed in 70.78s**.
- `.venv/bin/python -m compileall -q vramd tests` completed successfully; `vramd config validate` reported `Configuration is valid.`
- This validates orphaned-turn interruption, preservation of live queued turns, terminal-result reconciliation, and compatibility with managers that do not enable conversation storage. No model was loaded, no inference was run, and no GPU operation occurred.

## 2026-12-06 — Managed attachment transport and multimodal conversation turns validated

- Added authenticated conversation-scoped image upload, raw-byte read, and deletion routes for bounded JPEG, PNG and WebP files.
- Added durable multimodal turn submission. The API validates attachment IDs, conversation ownership, stored MIME/size/hash metadata, and request-level image limits before resolving references to the inference message format. Prior user-turn image references are restored into later inference history.
- The user pulled the changes and ran `tests/test_conversation_api.py`, `tests/test_conversation_attachments.py`, and `tests/test_api_server.py`: **155 passed in 73.30s**. Python compileall passed. No model was loaded, no inference was run, and no GPU operation occurred.
- Updated the active roadmap, development status, and HTTP API documentation. The browser composer still uses its existing stateless chat-completions path; persistent conversation IDs, managed uploads, and sidebar history remain the next UI integration stage.

## 2026-12-06 — Protect standalone API cleanup from repeated Ctrl+C

- The standalone API entry point now changes SIGINT handling to ignore further Ctrl+C signals once cleanup begins, preventing a second interrupt from aborting API or manager teardown.
- Added focused entrypoint regression coverage asserting SIGINT is ignored before API and manager cleanup, alongside the existing test that ensures manager cleanup still runs if API shutdown raises.
- Source and test commits are present on `vmm-sleep-wake`; local validation is pending. This change affects only standalone API shutdown and does not change manager or worker lifecycle policy.

## 2026-12-07 — Repeated-interrupt shutdown protection validated

- The user pulled the SIGINT cleanup protection and ran `tests/test_api_entrypoint.py`, `tests/test_api_server.py`, `tests/test_conversation_api.py`, and `tests/test_conversation_attachments.py`: **157 passed in 75.66s**.
- Python compileall and `node --check vramd/web/app.js` both passed.
- The user also started the standalone API and sent two Ctrl+C interrupts. The manager stopped cleanly without a traceback, confirming the additional SIGINT is ignored during teardown.
- No model was loaded, no inference was run, and no GPU operation occurred.

## 2026-12-07 — Persistent streamed and multimodal chat integration implemented; validation pending

- Extended the existing chat-completions path with optional persistent conversation metadata. The API validates the conversation and attachment references, persists the user message before inference, links the manager request ID, and stores the assistant completion or failure/cancellation outcome.
- The same persistence bridge is used by the existing non-streaming multimodal path. Normal text chat remains on the existing SSE stream; image-bearing turns remain on the existing bounded non-streaming multimodal path.
- Added mock-only API coverage for streamed user/assistant persistence, duplicate client-message rejection, and multimodal attachment-reference persistence.
- Connected the browser composer to lazy conversation creation and managed image uploads. Added sidebar history loading, conversation restore (including authenticated image retrieval), rename and deletion. The existing in-memory request-history restore remains separate.
- Updated the active roadmap, status, and HTTP API reference. All implementation changes in this entry await local validation; no model load, inference, or GPU operation is required for the tests.

## 2026-12-07 — Persistent conversation backend and browser integration validation

- Corrected the multimodal upload response contract in the browser composer and regression test: the managed attachment API returns `attachment_id`, not `id`.
- User validation on 2026-12-07: `tests/test_conversation_api.py tests/test_api_server.py tests/test_conversation_attachments.py -q` — **158 passed in 78.41s**; `node --check vramd/web/app.js` passed.
- At the preceding checkpoint, Python `compileall` and the Node streaming (**3 passed**), Markdown renderer (**2 passed**), and request-history (**9 passed**) suites also passed.
- Persistent text streaming, multimodal persistence, attachment ownership/metadata validation, and duplicate-turn rejection are covered by the focused backend tests. Browser end-to-end workflows (conversation creation/reopen, rename/delete, image upload/restore, and failed/cancelled turns) remain pending.
- No model was loaded and no GPU inference was run.


## 2026-12-07 — Persistent chat failed-turn context hardening

- Fixed the browser composer so a user message remains in the in-memory model context when its persistent turn request has been submitted but later fails or is cancelled. Previously the catch path restored the entire pre-submit history, so a subsequent turn could omit the user message even though it remained in the saved conversation.
- Requests rejected before persistent turn submission still restore the prior in-memory history.
- The user pulled commit `1e76daa` and ran `node --check vramd/web/app.js`, `node tests/test_streaming.js`, `node tests/test_markdown_renderer.js`, and `node tests/test_request_history.js`: all passed (**14 Node tests total**).
- This validates syntax and existing JavaScript unit suites, not browser-level conversation workflows. New/multi-turn conversation creation, refresh/reopen, rename/delete, image upload/restore, and interrupted-turn display still require browser acceptance. No model was loaded, no inference was run, and no GPU operation occurred.


## 2026-12-07 — Clear submitted image attachments after interrupted turns

- Follow-up hardening: when a persistent turn has been submitted and then fails or is cancelled, the browser now clears its composer-side pending image list. The submitted images are already represented by durable attachment references in the conversation; leaving them queued would silently attach the same files again to the next user turn.
- The change is committed as `d7e3bd9`; local JavaScript and browser validation are pending. No model load or inference is needed.


## 2026-12-07 — Local document Library foundation implemented; validation pending

- Added a standalone managed Library store with SQLite metadata and private
  local file storage, configured independently at
  `~/.local/share/vramd/library` by default.
- Implemented bounded TXT/Markdown/PDF registration, safe generated storage
  keys, filename and MIME validation, UTF-8 and PDF-signature checks, and
  SHA-256 verification when reading stored bytes.
- Added authenticated API routes for upload, paginated listing, metadata,
  original-content retrieval and deletion. The API does not accept arbitrary
  local filesystem paths.
- Replaced the Library placeholder with a browser workspace supporting
  multi-file upload, metadata listing, text/Markdown preview, download and
  deletion.
- The stored documents remain opaque. No text extraction, PDF parsing,
  indexing, embedding, retrieval or inference-context integration was added.
- Consolidated local validation and browser acceptance are pending. No model
  was loaded and no GPU/inference operation was performed.

## 2026-12-07 — Fix Library batch validation blockers

- The first consolidated local validation found that the Library API imported
  `MAX_LIBRARY_FILE_BYTES` from `vramd.db`, but the package did not re-export
  that constant. Added it to the package imports and `__all__`.
- The same validation found literal newlines inside four JavaScript string
  literals in interrupted-generation handling. Replaced them with escaped
  newline sequences for cancelled/interrupted answer and thinking text.
- Fixes committed as `f855670` and `2e9cfe7`. Consolidated local validation
  must be rerun before marking the Library foundation validated.

## 2026-12-07 — Fix LibraryStore connection helper calls

- The next consolidated validation collected successfully and passed 191 tests,
  but four Library tests exposed calls to a nonexistent `_connect()` method.
  The store's context-managed SQLite helper is named `_connection()`.
- Updated all five affected call sites (save, list, metadata, read and delete)
  to use the existing helper. Commit: `eb66ed4`.
- Library and full regression validation remain pending.

### Configuration inventory — implementation in progress — 2026-12-07

- Centralized the runtime-editable Settings allowlist in the configuration
  module so the manager and UI metadata share one source of truth.
- Added `GET /v1/config/schema`, which inventories every active configuration
  field, maps it to its TOML section, and marks it session-editable,
  restart-required, or application-internal. The API omits the API key file
  path and never exposes credential contents.
- Added a collapsed, read-only Advanced and service configuration section to
  Settings. It groups non-editable values and explains whether they require a
  restart or are application-managed. The schema is cached in the browser rather
  than fetched on every status refresh.
- Added API and source-contract regression coverage. Local validation is
  pending; this does not add persistent config writes or change the runtime
  editable allowlist.

- The roadmap and current implementation status now track the configuration
  inventory slice as source-complete but awaiting local and browser validation.
- The inventory also exposes each field's declared default and applicable
  validation constraints, and the advanced Settings rows display those beside
  the current value. The schema endpoint remains read-only.


## 2026-12-07 — Include factory-backed configuration defaults

- The configuration schema inventory now resolves Pydantic `default_factory`
  values as well as literal defaults, so list-valued settings such as
  `supported_formats` display their actual declared defaults rather than
  appearing to have no default.
- Defaults are normalized to JSON-safe values, including filesystem paths.
- Extended the API regression test to verify factory-backed, path and nullable
  defaults. Local validation remains part of the consolidated checkpoint.


## 2026-12-07 — Isolate optional configuration inventory failures

- The Settings schema inventory is an additive read-only enhancement. Its API
  failure previously rejected the dashboard's main `Promise.all` refresh and
  could make the entire UI appear disconnected even while status, resources,
  models and requests remained available.
- Moved schema loading behind the core dashboard refresh and added a safe
  unavailable state for the advanced section. Existing Settings controls and
  the rest of the dashboard remain usable if the inventory endpoint fails.
- Added a source regression test. Local JavaScript and dashboard tests remain
  pending in the consolidated validation batch.


## 2026-12-07 — Make persistent chat turn submission exclusive

- Identified a concurrency window in persistent chat submission: two requests
  with the same client message ID could both observe an unlinked user message
  before either scheduler request ID had been attached, potentially starting
  duplicate inference.
- Added an atomic SQLite claim on the existing user-message row. Only one
  submission can claim an unlinked message; a competing submission receives
  HTTP 409. The claim is replaced with the scheduler request ID after enqueue.
- If the process exits between claiming and scheduler linkage, startup
  reconciliation sees the pending claim and records the turn as interrupted.
  No schema migration or new table is required.
- Added database claim/link tests and a concurrent API-helper regression test.
  Local validation remains pending; no model or GPU activity is involved.


- Follow-up review covered the SSE path before inference starts: if the client
  disconnects while the initial stream event is being written, the API now
  persists a cancelled outcome against the pending claim instead of leaving a
  claimed turn blocked until the next application restart.


## 2026-12-07 — Add actionable Library operation errors

- Added operation-specific API error codes for Library listing, reading,
  uploading and deletion failures. Storage details remain in server logs and
  are not exposed in public error messages.
- Added matching shared browser guidance and API/Node regression coverage.
- This extends the existing centralized error contract to the new Library
  workspace. Local validation remains pending.


- Follow-up error-catalogue review found that the existing
  `conversation_submission_failed` code was falling back to generic guidance.
  Added a specific recovery instruction to retry with the same client message
  ID, which reuses the saved user turn instead of duplicating it. Added a Node
  regression assertion.


## 2026-12-07 — Persistent user configuration overrides

- Added a user-level JSON override file under `~/.config/bettervramd/`
  (respecting `XDG_CONFIG_HOME`) instead of modifying the repository's
  `config/default.toml`.
- Startup precedence is base TOML, persistent user overrides, then
  `VRAMD_*` environment overrides. Explicit alternative TOML files do not
  automatically consume the default user's override file.
- Added validation before writes, atomic replacement, owner-only file and
  directory permissions, symlink rejection, and preservation of existing
  override keys when only some settings are updated.
- Added `POST /v1/config/persist`, which explicitly saves restart-required
  settings and returns a restart notice. The advanced Settings panel now has a
  separate persistent-save action; the existing `PATCH /v1/config` remains
  session-only.
- Added focused configuration persistence, API and dashboard source tests.
  Local validation and browser acceptance are pending. No model load, inference or GPU operation is
  required.



### Race-safe persistent conversation restoration — implementation — 2026-12-07

- Saved conversation restoration previously cleared the visible transcript before
  all managed image attachments had been fetched. A failed image read could leave
  the user with a partially rendered or empty chat.
- Selecting another conversation while an earlier restore was still hydrating
  images could allow the older request to finish last and overwrite the newer
  selection.
- Restoration now stages and hydrates the complete transcript before changing
  the DOM. A monotonically increasing load sequence invalidates stale requests;
  New chat also invalidates an in-flight restore. Chat submission is blocked
  while the selected conversation is being restored.
- Added a focused dashboard source regression test. Local test, compile and
  JavaScript syntax validation are pending. No model load or GPU operation is
  involved.


## 2026-12-07 — Race-safe persistent conversation restoration validated

- The user pulled the atomic transcript restoration, stale-load sequence guard,
  composer submission guard, reset invalidation, and focused regression test.
- Focused validation: `tests/test_dashboard_feedback.py`,
  `tests/test_conversation_api.py`, and
  `tests/test_conversation_attachments.py` — **56 passed in 12.78s**.
- Python `compileall -q vramd tests` and
  `node --check vramd/web/app.js` completed successfully.
- All Node request-history, streaming, and Markdown-renderer suites passed:
  **14 tests, 0 failures**.
- This is automated/source-level validation. Browser acceptance of rapid
  conversation switching, failed image hydration, and submission during
  restoration remains pending. No model was loaded, no inference was run, and
  no GPU operation occurred.


## 2026-12-07 — Explicit Library-to-Chat attachments implemented; validation pending

- Added an explicit `Attach from Library` picker to the chat composer. Users can
  select TXT and Markdown documents; PDF entries are visible but disabled because
  PDF text extraction has not been implemented.
- The composer reads selected files through the existing authenticated Library
  content route and keeps the selected text attached to that user turn only.
  The request is bounded to four documents and 128 KiB combined.
- Conversation turn handling verifies each document ID and its filename, MIME
  type, size and SHA-256 metadata against the Library store before resolving it
  into inference context. Document text is clearly labelled as untrusted context.
- Verified UTF-8 text is snapshotted into the saved conversation message. Later
  turns can continue using that snapshot even if the original Library entry is
  deleted. Client-supplied snapshots are rejected; only the server can create
  them after verification.
- Added API regression tests for successful attachment, durable snapshots after
  source deletion, forged metadata, PDF rejection, combined size limits and
  client-supplied snapshot rejection.
- Local tests, compile checks and browser acceptance have not yet been run for
  this feature. No model loading, inference or GPU operation is required.


## 2026-12-07 — Harden Library chat attachment history and picker

- Saved conversation messages now contain server-verified UTF-8 snapshots alongside
  Library file identity and integrity metadata. Future turns validate snapshot
  size and SHA-256 rather than depending on the source Library file remaining
  present.
- Idempotent conversation retries compare Library references without the
  server-added snapshot field and reuse the stored snapshot. This avoids
  accidental conflicts when a submitted turn is retried after its source file
  has been removed.
- The chat composer expands snapshots to ordinary text parts for the inference
  request while preserving structured references in the conversation record.
  Reloaded conversations retain document chips and the snapshot text needed for
  later turns.
- The picker now pages through the Library rather than limiting selection to
  the first page. Stale picker responses are ignored, and sending, switching
  conversations, or starting a new chat is blocked while selected Library
  content is being read.
- Automated validation and browser acceptance remain pending for this follow-up.


## 2026-12-07 — Reconcile main-only documentation commits with vmm-sleep-wake

- Audited GitHub branch heads and commit history. `main` is at
  `03ca051533cd2bbf367393f37ccc4a51d72f10b6`; `vmm-sleep-wake` was at
  `16f38ab86c47f46d28b248565918eb1eb4cf5934` before this reconciliation.
- The three commits exclusive to `main` are documentation-only:
  `e01899e40c144581a65214ad0847bf477df7c524` (configuration reference),
  `ccc3b971baaa30c3da238f3f939ea192ee7f83d1` (conversation persistence roadmap),
  and `03ca051533cd2bbf367393f37ccc4a51d72f10b6` (conversation database status).
  They contain no application or test source changes.
- Their substantive configuration, roadmap and status material is already
  represented in newer branch versions. The branch has progressed further:
  conversation API/WebUI integration, image attachment persistence, startup
  reconciliation, Library management, and explicit TXT/Markdown Library
  attachments with durable conversation snapshots. Therefore, merging the
  older `main` documents wholesale would regress current documentation.
- Updated `docs/CONFIGURATION.md` to remove the obsolete statement that
  conversation API/WebUI integration is pending and document the implemented
  conversation and Library paths and their current limits.
- Clarified the roadmap boundary: the permissioned Tools/Plugins catalog and
  configuration foundation is approved; model-initiated tool execution and
  resource-aware orchestration remain an unapproved future design, consistent
  with `docs/FUTURE_IDEAS.md`.
- Created merge commit `a944257f695531c91788681e8ca3a13206eb9239` with the
  reconciled `vmm-sleep-wake` tree and the `main` head as its second parent.
  The branch now contains the three main-only commits in its ancestry; the
  resolved branch tree retains the newer implementation and documentation.
- No source code was merged from `main`, no branch ref was force-moved, and no
  local machine/Commander operation was performed.


## 2026-12-07 — Permissioned plugin catalog foundation

- Added a persistent, local plugin descriptor catalog under the user's
  `~/.config/bettervramd/plugins.json` path (respecting
  `XDG_CONFIG_HOME`), using atomic writes and owner-only file permissions.
- Descriptors declare an ID, display name, description, and requested
  permissions. Entries default disabled; granted permissions are restricted to
  a fixed allowlist and must be a subset of the descriptor's request.
- Added authenticated API routes to list, add, update and remove descriptors.
  The API explicitly reports `execution_available: false`.
- Replaced the Tools/Plugins placeholder with catalog management UI. Users can
  add descriptors, enable/disable them, grant/revoke requested permissions and
  remove entries. The composer Tools menu links to this workspace while
  continuing to state that executable tools are unavailable.
- The catalog is metadata/configuration only. No plugin code is installed,
  imported or executed; no external service is contacted; permission grants
  remain dormant. Model-initiated tool calls and resource-aware scheduling
  remain outside the approved scope.
- Added catalog unit tests and HTTP API regression tests. They have not yet
  been run; validation is deferred to the consolidated final test session.
  No model loading, inference or GPU operation was performed.



## 2026-12-07 — Add explicit CLI unload-all target

- Corrected `model unload all`: the CLI had been forwarding the literal
  string `all` as a model name, although the lifecycle API already supports
  releasing all tracked workers and mappings when called without a name.
- The CLI now translates the explicit `all` target to that existing lifecycle
  operation, reports the all-resource scope, and keeps every model registered.
- Updated help text and added a JSON output regression test.
- No tests, compilation, model loading, or GPU operations were performed.


## 2026-12-07 — Add manager-level projector persistence integration coverage

- Added a public-API integration test for projector association persistence
  across manager reconstruction, backed by the real on-disk model registry.
- The test uses temporary placeholder GGUF files and a GPU-disabled manager;
  it does not start monitors or workers and does not load model weights.
- Automated execution remains deferred to the consolidated validation session.


## 2026-12-07 — Harden interactive shell history permissions

- Ensured an existing shell history file is restricted to owner-only access
  before readline loads it.
- Missing history files are created with mode 0600; the containing state
  directory remains mode 0700.
- Added tests for both first-run creation and tightening permissions on an
  existing history file.
- No tests or compilation were run; validation remains consolidated.


- Extended multi-model lifecycle coverage to exercise the all-resources unload
  path directly: every retained worker is stopped, mappings are cleared, and
  model registrations remain intact. Test execution is still deferred.


## 2026-12-07 — Harden plugin catalog storage

- Rejected symlinked catalog directories/files and non-regular catalog files,
  including a no-follow open and descriptor revalidation before reading
  bounded JSON content.
- Enforced owner-only catalog-directory permissions (0700) and file
  permissions (0600) on POSIX. Atomic replacement now fsyncs the containing
  directory after the rename.
- Added regression tests for symlinked directory/file rejection and directory
  permissions.
- No tests or compilation were run; validation remains consolidated. No
  plugin execution, external connections, model loading, or GPU operations
  were performed.


## 2026-12-07 — Add interactive CLI configuration controls

- Added shell-accessible configuration inventory, session updates, persistent
  overrides, and selective reset commands.
- Session changes go through the manager's validated runtime-editable
  allowlist. Persistent changes use the existing private override store and
  are explicitly reported as taking effect on the next launch.
- Added per-load GPU policy, context size and CPU thread options to
  `model load`. Context size is used for admission estimates and worker launch;
  per-worker GPU policy and configuration are preserved through inference,
  retained-worker wake and recovery.
  Incompatible overrides against a retained worker fail with an instruction to
  unload it first.
- Added parser, handler and lifecycle regression tests. No tests or compilation
  were run; validation remains consolidated. No model or GPU operations occurred.



### 2026-12-07 — Advanced configuration workspace implementation

- Replaced the advanced read-only inventory with schema-driven per-field editors for all non-secret, non-internal settings.
- Added validated per-setting persistent save/reset actions using the existing atomic private override store; session Apply remains separate.
- Current/default values and schema constraints are displayed, with responsive controls for booleans, numbers, enums, arrays, paths and strings.
- Added a dashboard source regression test. Consolidated validation and browser acceptance remain pending; no model or GPU activity was performed.



### 2026-12-07 — Correct model-switch lifecycle confirmation

- Updated WebUI confirmation and success feedback to reflect manager-controlled sleep/retention, with unload as a conditional lifecycle outcome rather than a guaranteed switch step.
- Added a source regression test linking the confirmation language to the lifecycle sleep and retained-worker policy.
- Tests and browser acceptance remain deferred; no model or GPU operations were performed.



### 2026-12-07 — Persistent Settings inventory synchronization

- Refresh and cache the advanced configuration inventory after persistent save/reset operations.
- Separate a successful settings mutation from a subsequent inventory-refresh failure to avoid misleading failure feedback.
- Added source regression assertions; tests remain deferred to the collective validation session.



### 2026-12-07 — Safe API token-file path configuration

- Exposed the API bearer-token file path as editable configuration metadata while keeping token contents entirely out of API responses and Settings rendering.
- Added persistent path override and clear semantics, plus updated API/configuration source regression tests.
- Consolidated validation remains pending.


## 2026-12-07 — Isolate request-detail selection by workspace list

- Request detail expansion was already restored after background refreshes, but a single shared selected-request ID was used by both the Monitoring request list and the queue drawer.
- Changed the browser state to keep the selected request independently for each list. Refreshing either view now restores only that view's expanded request and cannot implicitly open or close the same request in the other view.
- Extended the existing source regression test to cover both list renderers and their independent selection state.
- Tests and browser acceptance remain deferred to the consolidated validation session. No model or GPU operation was performed.


## 2026-12-07 — Improve CLI command-group help

- Running a command group without a subcommand (for example, `vramd model` or `vramd config`) previously fell back to the top-level help, which did not explain the commands available inside that group.
- The parser now retains the most specific parser for incomplete command groups and displays that parser's help without starting the manager.
- Added regression coverage for the model and config command groups.
- Tests remain deferred to the consolidated validation session.


## 2026-12-07 — Make Monitoring refresh resilient to partial API failures

- Replaced the all-or-nothing Monitoring refresh request group with independent settled results for status, resources, budget, models, queue, request history, and configuration.
- Successful sections now update even when another endpoint fails; failed sections retain their last valid data. The API connection indicator distinguishes fully available, partially available, and unavailable states.
- Added a Monitoring freshness/status line that identifies failed endpoints and an explicit Refresh now control.
- Added source regression coverage for partial refresh handling and the new controls. Validation remains deferred to the user's consolidated session.


## 2026-12-07 — Make CLI set serialization deterministic

- The shared CLI serializer now sorts set values before converting them to JSON or human-readable output. This avoids run-to-run ordering changes in script-facing output while preserving list and tuple order.
- Added regression coverage for JSON serialization of set-valued fields. Validation remains deferred to the consolidated session.


## 2026-12-07 — Align queue CLI help with cancellation and history behavior

- Updated `queue list` help to describe the full request lifecycle history rather than only queued/completed requests.
- Updated `queue cancel` help to explain that queued requests are cancelled immediately while running requests receive cooperative cancellation requests.
- Added parser-level regression coverage for the help text and request identifier parsing. Validation remains deferred to the consolidated session.


## 2026-12-07 — Share GPU policy parsing across CLI commands

- Removed the duplicate GPU policy parser from `model` and reused the shared `parse_gpu_policy` implementation already used by resource estimates.
- Model load and resource estimate now share identical accepted values, range checks, and argument errors.
- Added regression coverage for out-of-range ratios in both command groups. Validation remains deferred to the consolidated session.


## 2026-12-07 — Improve model-name resolution in the CLI

- Model loading now accepts a unique case-insensitive prefix of a registered model name, so a short input such as `qwen` can resolve to its sole matching registration.
- Ambiguous prefixes fail safely and list only the matching model names. Unknown names list registered choices, or explain how to register the first model when the registry is empty.
- Exact registered names continue to take precedence, and GGUF file-path loading remains supported.
- Added focused regression coverage for unique prefixes, exact-name precedence, ambiguity, and unknown-name guidance. Tests remain deferred to the consolidated validation session.


## 2026-12-07 — Add interactive selection for ambiguous model names

- When an interactive terminal load uses a prefix matching multiple registered models, the CLI now displays a numbered list and prompts for a selection before starting the load.
- The list includes an explicit cancel option. Invalid entries are re-prompted; EOF and cancellation stop safely without loading a model.
- JSON and non-interactive invocations do not prompt, preserving scriptability and returning the existing ambiguity guidance.
- Added regression coverage for selection, cancellation, and JSON non-interactive behavior. Tests remain deferred to the consolidated validation session.


## 2026-12-07 — Improve WebUI lifecycle failure guidance

- Model load, unload, and retained-worker recovery failures now remain visible in the model details panel with operation-specific headings, normalized error text, and recovery guidance.
- Load failures explain that registration is preserved and direct the user to check worker state before retrying. Recovery failures explain that registration remains intact and cleanup state should be refreshed before another attempt.
- Successful unload/recovery clears stale lifecycle failure details. Added source regression coverage for all three failure paths. Browser and automated validation remain deferred to the consolidated session.


## 2026-12-07 — Make queue history readable in the CLI

- Replaced the human-readable queue history's full scheduler dataclass dump with a focused six-column summary: request ID, model, status, phase, priority, and local creation time. This avoids squeezing prompt/message/result/configuration fields into unreadable one-character table columns.
- `queue list --json` continues to emit the complete scheduler snapshots for scripts and detailed inspection.
- Added source regression coverage for the compact projection and metadata preservation. Tests remain deferred to the consolidated validation session.


## 2026-12-07 — Consolidated local validation and unload-all correction

- Desktop Commander ran the full Python suite on the local vmm-sleep-wake checkout: 687 passed in 88.88s.
- compileall, git diff --check, JavaScript syntax checks for app.js and all browser helper modules, and the 14 Node request-history/streaming/Markdown-renderer tests passed.
- CLI smoke checks passed for root/model/queue help, plain and JSON version output, and JSON configuration validation.
- The validation pass found that model unload all had been routed through unload_model(None), whose actual default semantics unload only the active model. Added explicit unload_all_models() manager and all_models=True lifecycle paths; the CLI now uses the explicit all-resources operation. Model registrations are preserved.
- Corrected stale regression fixtures/assertions to use the current manager symbol, typed event callback, JSON-mode flags, current ASCII formatting/help behavior, current WebUI helper call sites, and the actual non-strict PDF reader setting.
- No model was loaded and no inference or GPU workload was run. The GPU remained at approximately 17 MiB used / 0% utilization after validation.
- The optional pypdf package is not installed; PDF parser behavior was covered with a controlled test double. Live PDF parser and browser acceptance remain pending.


## 2026-12-07 — Live GTX 1050 lifecycle acceptance

- Loaded the registered default Qwen 2.5 Coder 3B model in the persistent management shell: ready at context 2048 with 19 GPU layers; approximately 1256 MiB device memory while awake.
- First inference returned the exact requested OK.
- Verified automatic SLEEP 2.0 after inference: context released, CUDA VMM weights unmapped, worker remained running, and GPU memory fell to approximately 78 MiB.
- Verified automatic WAKE on the next inference: logs recorded WAKE completion and model/context restoration; inference completed, followed by another successful SLEEP.
- Ran model unload all: Resources Released reported Yes; final status showed zero active/retained/cached workers while both model registrations and the default selection remained.
- Gracefully exited the shell. No llama-server process remained; GPU returned to 33 MiB used / 0% utilization.
- Two later constrained prompts produced repeated or truncated model text, although the inference requests completed. This is recorded as output-quality/token-budget behavior, not a worker lifecycle failure.
- Browser acceptance and live optional-pypdf parsing remain outstanding.


## 2026-12-07 — Non-GPU API, dashboard asset and live PDF parser acceptance

- Ran 237 focused Python tests across PDF extraction, conversation database/attachments/API, API server, and dashboard feedback: all passed in 83.39s.
- Started an isolated GPU-disabled manager and ephemeral loopback HTTP API. Health, status, resources, resource budget, models, queue, paginated requests, config, dashboard HTML, and JavaScript/CSS assets all returned HTTP 200 with non-empty content.
- Verified malformed queue submission returns HTTP 400 with the structured API error contract.
- Installed optional pypdf 6.21.4 into `/tmp/bettervramd-pypdf` only; the project virtual environment and dependency files were not modified. A generated real text PDF extracted the expected content; encrypted and malformed PDFs were rejected with the expected application errors.
- The API manager used temporary database/storage paths, GPU monitoring was disabled, and no model worker was started. The temporary server was stopped afterward.
- This was HTTP/API and parser acceptance, not interactive browser acceptance. Desktop Commander in this session has no browser-control interface; user-driven checks of navigation, chat composer, conversation restoration, attachments, responsive layout, and keyboard behavior remain pending.


## 2026-12-07 — User browser acceptance and product feedback

- User manually accepted dashboard navigation/workspace loading, model registry display, Library TXT/Markdown upload/preview/download/delete, and Chat image attachment selection/preview/removal. Layout was reported usable at the user's normal browser size.
- The isolated browser test server was stopped after acceptance. No model load, inference, or persistent Settings edit occurred.
- Recorded a Chat composer enhancement request: automatic Markdown ordered/unordered list continuation while editing. Current composer is a native textarea; markdown-it is a message renderer, not an editor. Current Enter submits and Shift+Enter inserts a newline.
- Recorded that user-facing Tools/Plugins registration/discovery/onboarding and supported integration types are not yet designed. Current catalog descriptors and permission grants remain non-executable; no plugin code or external service is activated.

## 2026-12-07 — Monitoring runtime lifecycle overview

- Added a dedicated Monitoring overview for manager state, active and default model, retained/awake/sleeping/quarantined worker counts, and lifecycle errors.
- Kept worker lifecycle details separate from the existing device-wide RAM/VRAM meters and request history to avoid conflating model worker state with telemetry or scheduler history.
- Added a dashboard regression test for the new markup and status-to-view bindings. The test has not yet been run; browser acceptance is also pending.

## 2026-12-07 — Monitoring telemetry unavailable-state handling

- RAM and VRAM cards now validate required measurements before calculating percentages or displaying usage.
- Missing or incomplete system/GPU telemetry is shown as unavailable rather than misleading zero usage; optional available-RAM values remain independently optional.
- Added dashboard source regression coverage. Tests have not been run, and browser acceptance remains pending.

## 2026-12-07 — Correct interactive shell command discovery

- Updated the management-shell welcome panel to list every command available inside the shell, including `version`, `run`, `chat`, and `cache`, which were previously omitted.
- Added a source regression test to prevent the welcome command summary from drifting away from the registered CLI surface.
- Validation remains pending under the project validation policy; no local tests or GPU operations were run.

## 2026-12-07 — Expand Monitoring worker diagnostics

- Monitoring now lists each retained worker by registered model name, lifecycle state, process-running/tracked status, sleeping state, and quarantine status.
- The worker summary now includes the configured retained-sleeping-worker limit, so the pool count has operational context.
- Added regression assertions for the new fields and status rendering. Validation and browser acceptance remain pending; no model/GPU work was performed.


## 2026-12-07 — Keep Settings stable during background polling

- Background dashboard refresh continues to update live operational and monitoring data every five seconds, but it no longer rebuilds the advanced Settings editor after its initial successful render.
- Explicit advanced-setting save/reset operations remain responsible for refreshing the configuration inventory. Regular Settings form edits continue to be protected by the existing dirty-state guard.
- Added a source regression test to ensure the periodic refresh path cannot repeatedly recreate advanced editor controls. Tests and browser acceptance for this change remain pending.

## 2026-12-08 — CLI load estimates and readable configuration inventory

- Added `model load --estimate`, which uses the selected/default registered model and the same GPU, context, parallel-slot, and thread overrides as a load, but does not start or wake a worker. `--force` is rejected with estimate mode because no load/admission override occurs.
- Added parallel-slot configuration to `model load`. Expanded `resource estimate` with context size, parallel slots, and thread count, in addition to GPU policy. The manager validates temporary options without mutating global configuration; context/parallel values feed both betterVRAMd's estimator and llama.cpp's no-allocation fit helper, while threads configure the helper's compute-buffer estimate.
- Replaced the compressed human-readable `config list` table with grouped, wrapped records showing current/default values, type, editability, persistence, constraints, and descriptions. The existing JSON inventory remains unchanged.
- Added focused CLI, config-rendering, and llama-fit thread-override regression tests. **Tests and syntax checks were not run**; they remain for the user's consolidated validation session. No model was loaded, no inference was run, and no GPU activity was performed.


## 2026-12-08 — Reconcile Advanced Load Options scope

- Corrected Priority 1 item 14 in `ROADMAP.md`: Advanced Load Options are temporary per-load/worker-lifetime overrides, not persistent per-model settings.
- Blank values inherit global Settings. Explicit GPU/context/parallel values must not mutate global configuration or the model registry; ordinary one-click Load continues to use global defaults.
- This records the user's clarified product decision and prevents the earlier roadmap wording from reintroducing persistent per-model overrides.
- No source code or tests were changed or run in this documentation-only correction.


## 2026-12-08 — Design conversation prompt editing and regeneration

- Reviewed the current SQLite conversation schema, durable turn submission/recovery API, managed attachment ownership, Library snapshots, and Chat transcript/context handling.
- Added `docs/CONVERSATION_EDIT_REGENERATE.md`. The proposal recommends non-destructive branching for both editing a prior user prompt and regenerating its assistant response, preserving the original conversation and its later turns.
- The design identifies required schema work for branch ancestry and saved generation options, server-side managed-image cloning, Library snapshot preservation, idempotent fork creation, existing incomplete-turn context rules, UI behavior, and regression coverage.
- Updated Priority 1 item 12 in `ROADMAP.md` to mark the design prepared and implementation pending explicit product approval. No message history mutation, schema change, API route, or UI action was implemented.
- Also reconciled Priority 1 item 14 to retain the agreed temporary per-load Advanced Load Options behavior; no persistent per-model overrides.
- No tests or builds were run. This was source review and documentation work only; no model or GPU activity occurred.


## 2026-12-08 — Audit orderly application shutdown

- Audited the existing WebUI Close Application action, `POST /v1/app/shutdown`, standalone API entrypoint, API request-admission/drain logic, queue-consumer stop, and manager cleanup ordering.
- Confirmed the feature is already implemented at source level: the standalone entrypoint waits for the shutdown signal, API teardown drains active handlers before stopping the queue consumer, and `manager.stop()` runs in the entrypoint's `finally` path.
- Confirmed focused API regression tests cover shutdown signaling, invalid options, admission closure, stalled-request timeout, and stop/restart synchronization; dashboard source regression coverage checks the button and API call.
- Updated `ROADMAP.md` and `DEVELOPMENT_STATUS.md` to reflect the implementation and retain full browser/end-to-end service acceptance as pending. No source changes were needed.
- No tests or builds were run. No model or GPU activity occurred.


## 2026-12-08 — Approve and begin non-destructive conversation branching

- The user approved the proposed Edit/Regenerate behavior: both actions create a new conversation, and the original conversation plus its later turns remain intact.
- Added SQLite schema version 3 with nullable branch ancestry metadata, a fork-operation idempotency table, and a validated nullable generation-options JSON field on messages. Existing schema versions migrate forward; legacy messages without options remain valid.
- Conversation-turn submission now persists the effective model, max tokens, temperature, top-p, and explicitly selected Thinking state on the user message. The API excludes transient timeout/force/stop controls and secrets from the saved options.
- Added regression coverage for option round-tripping, validation, legacy messages, and API persistence. Updated the schema migration expectation.
- Tests and syntax checks were not run. Atomic fork creation, context-eligible prefix copying, managed-image cloning, API actions, and browser controls remain outstanding. No model was loaded, no inference was run, and no GPU activity occurred.


## 2026-12-08 — Implement conversation branch persistence and API

- Implemented atomic SQLite branch creation with a stable parent/source-message relationship, fresh message IDs, no copied scheduler request IDs, and operation-ID idempotency bound to the source and operation type.
- Added prefix filtering for incomplete/unanswered exchanges and useful partial text from failed, cancelled or interrupted turns. The selected user prompt is copied as-is for Regenerate or replaced for Edit.
- Added managed-image clone staging. Source image bytes are integrity-verified, copied to new storage keys, and registered with new conversation-scoped IDs in the branch transaction. Source ownership and MIME/size/SHA-256 metadata are revalidated in the transaction. Staged files are removed on failure or duplicate idempotent retry.
- Added POST /v1/conversations/{id}/branches for Edit and Regenerate. Regenerate requires a persisted terminal assistant outcome. Edit/Regenerate generation settings are retained on the selected user message; the branch does not inherit request IDs.
- Added database and HTTP regression tests for source immutability, eligible-prefix filtering, idempotency, edit/regenerate behavior, and image cloning. Updated the design, roadmap, development status, and HTTP API reference.
- Tests and syntax checks have not been run. Browser controls and branch switching remain outstanding. No model or GPU was used.


## 2026-12-08 — Complete source-level Edit/Regenerate browser integration

- Added accessible Edit controls to saved user messages and Regenerate controls to saved assistant responses, including messages from the current streamed turn after persistence metadata refresh.
- Edit opens the composer with the saved prompt, image previews, Library snapshots and saved generation settings. The composer disables attachment mutation while editing so existing attachments are not silently lost. Cancel restores the user's prior draft, attachments and settings.
- Submitting an edit or selecting Regenerate confirms the non-destructive branch, creates a branch containing the selected prompt with cloned attachments and a branch-scoped client message ID, then reuses that persisted message through the existing streaming path. This avoids duplicate prompt rows and image re-uploads while preserving Library snapshots and SSE behavior.
- Conversation history displays the parent relationship. Legacy messages without saved settings explicitly fall back to current defaults.
- Added shared prompt text/edit serialization helpers and Node regression cases proving that image references and immutable Library snapshots survive text edits. Added streamed/non-streamed generation-options persistence assertions.
- Updated design, status, roadmap and API docs. Tests and browser acceptance have not been executed; local verification remains the next checkpoint. No model or GPU was used.


## 2026-12-08 — Reuse persisted branch prompts for streaming inference

- Updated branch creation to assign the selected user message a branch-scoped client message ID and allow the API to save the effective generation settings selected for the branch.
- The browser now loads the complete branch, removes only the target prompt from its in-memory context (the rendered saved prompt remains visible), and submits the existing persisted message through the established streaming endpoint using its client message ID. The API claims that message instead of appending a duplicate.
- This preserves the branch's cloned managed-image references and trusted Library snapshots. It also avoids re-uploading images or sending server-managed Library snapshots as client-authored content.
- Added a database regression test for branch submission identity and generation-setting overrides. Tests and browser acceptance remain unexecuted.


## 2026-12-08 — Keep Edit payloads text-only and preserve trusted snapshots server-side

- Changed Edit API payloads to carry only replacement prompt text. The server merges that text into the saved source content, retaining the original managed-image references and Library snapshots before cloning the branch.
- This avoids trusting client-supplied PDF extraction snapshots and avoids sending server-managed Library snapshots back as client-authored content. The branch stream path then reuses the saved target message and its trusted content.
- Added regression coverage for text replacement preserving PDF snapshot metadata and image references, and changed the HTTP image-branch test to exercise Edit cloning.


## 2026-12-08 — Preserve legacy Library context and make branch retries fully idempotent

- Branch API validation now carries server-validated user-message content into the atomic database copy. This materializes snapshots for legacy Library references that predate snapshot persistence without mutating the source conversation.
- Added an early idempotency lookup before source attachment/Library validation or image staging. A retry now returns the existing branch even if the original attachment or Library source has since been removed; the transactional duplicate check remains as the race-safe fallback.
- Added regression coverage for legacy Library snapshot preservation, unchanged source content, and retries after deleting the original Library file.


## 2026-12-08 — Complete pending-branch recovery and failure-path coverage

- Reopening a branch whose selected prompt has not yet been submitted now restores that saved prompt, cloned attachments, and generation settings into the composer. The target prompt is removed only from the in-memory context before resubmission; its saved bubble remains visible, and the API reuses its branch-scoped client message ID.
- Generation settings can be changed while a branch prompt is still unsubmitted. The API updates only that generated branch prompt's settings before its first claim; ordinary message idempotency remains strict, and settings become immutable once claimed.
- Added explicit schema-v2 migration coverage and a failure-path API test proving staged image clones are removed when branch validation fails.
- Added source-conversation identity to branch notices and guarded against duplicate branch actions or switching chats during branch creation. JavaScript source syntax was checked; Python/Node suites and browser acceptance remain unexecuted.


## 2026-12-08 — Add migration and staged-file cleanup regression cases

- Added a schema-v2 fixture proving existing conversations survive migration to schema v3 with nullable branch metadata and generation options.
- Added an API failure-path test that forces invalid branch generation settings after managed-image clone staging and verifies the staged clone file is removed while the source attachment and transcript remain unchanged.
- Corrected the test's attachment-upload expectation to the API's actual HTTP 200 response. These tests are committed but have not been run locally.


## 2026-12-08 — Make interactive-shell failures script-visible

- Routed recoverable shell diagnostics (invalid shell quoting, unknown/incomplete commands, commands disallowed inside the shell, and non-zero command results) to stderr rather than stdout.
- The shell continues after recoverable command errors, but now preserves a non-zero eventual process exit status. Non-zero argparse failures such as unknown commands are also reflected; successful help requests remain non-failing.
- Added a shell regression test covering invalid quoting, incomplete commands, argparse errors, stderr routing, and the final exit code.
- Tests have not been run; this slice is queued for collective validation. No model was loaded, no inference was run, and no GPU activity was performed.


## 2026-12-08 — Preserve interruption status in the management shell

- The shell now returns status 130 when Ctrl-C interrupts its input prompt or a command handler reports cooperative cancellation with status 130.
- Subsequent recoverable errors do not downgrade an already-recorded interruption status.
- Added regression coverage for command cancellation and Ctrl-C at the shell prompt.
- Tests have not been run; this slice remains queued for collective validation. No model was loaded, no inference was run, and no GPU activity was performed.


## 2026-12-08 — CLI redirected-output and JSON-purity audit

- Strict JSON output now rejects non-finite numeric values instead of emitting the non-standard tokens NaN or Infinity. Existing deterministic set serialization is retained.
- Model-load JSON mode suppresses console lifecycle logging and progress, leaving stdout for the JSON result.
- The management shell and interactive chat now detect non-TTY stdin and omit interactive banners, prompts, and chat-only notices, keeping piped command output free of UI decoration. Interactive TTY behavior is unchanged.
- Added regression coverage for strict JSON rejection, complete redirected table values, and non-TTY shell output. Existing lifecycle reporter tests continue to cover plain redirected lines versus concise TTY updates.
- Tests and builds have not been run, as requested. This implementation slice is committed remotely and queued for collective validation. No model was loaded, no inference was run, and no GPU activity occurred.


## 2026-12-08 — Local document attachments in Chat

- Added an **Add files** control to the chat composer alongside the existing image picker and Attach from Library workflow.
- The local picker accepts TXT, Markdown (.md/.markdown), and PDF files. Selected files are saved through the existing Library upload API and attached to the current message immediately; this makes the retention behavior explicit rather than creating temporary, untracked uploads.
- Text files are read back from managed Library storage and checked against the stored byte size and SHA-256 metadata. PDFs use the existing explicit pypdf extraction endpoint and verify the extracted text digest before entering the prompt.
- The existing limits remain in force: up to four documents, 128 KiB combined extracted text, 10 MiB per source file, and the existing 100-page PDF limit. Scanned/image-only PDFs remain unsupported without OCR.
- Local files become durable Library references in conversation history, so saved-conversation restoration, edit/regenerate branching, and follow-up turns reuse the existing snapshot path. Partial upload failures preserve already prepared attachments and report that uploaded files may remain in the Library.
- Added a focused dashboard source regression test. Tests, JavaScript checks, builds, and browser acceptance have not been run; this slice is queued for collective validation. No model or GPU activity occurred.

## 2026-12-08 — Add local document attachments to CLI chat

- Added `/file PATH` to interactive CLI chat alongside the existing `/image PATH` command. TXT, Markdown and text-based PDF files are supported; file paths with spaces can be quoted.
- Local files are opened as regular files without following symlinks, bounded to 10 MiB, and checked for supported format and valid UTF-8 text. PDFs reuse the existing bounded pypdf extraction path; scanned/image-only PDFs remain unsupported without OCR.
- Extracted document text is included with the next user message and retained in in-memory chat history. The conversation-wide limit is four documents and 128 KiB of extracted text; `/clear` removes both history and pending attachments. Document and image attachments can be combined in one turn.
- Added focused regression coverage for attachment consumption/history, clearing, document-count and combined-text budgets, unsupported formats, and oversized text. Tests and syntax checks have not been run; collective validation remains pending. No model or GPU activity occurred.

## 2026-12-08 — CLI shell history and model selection hardening

- Hardened readline history against symlink redirection. Startup opens the history path with `O_NOFOLLOW` where available, checks the opened descriptor is a regular file, and enforces `0600`; inaccessible or unsafe history disables persistence without preventing shell use.
- History is saved to a mode-`0600` temporary file in the mode-`0700` state directory and atomically replaces the target. A swapped symlink is replaced as a directory entry rather than followed to its target.
- Fixed unique case-insensitive model-prefix resolution to pass the canonical registered name to the application, including case-insensitive exact names.
- Added regression coverage for pre-existing/swapped history symlinks and canonical model-name resolution. No tests, builds, or model/GPU activity were performed; collective validation remains pending.

## 2026-12-08 — CLI default-model chat acceptance coverage

- Added a regression test that verifies chat without `-m` delegates model selection to the manager, preserving active-model-first and persisted-default-second behavior.
- Added chat help assertions for `/file PATH`, `/image PATH`, and the implicit model selection order.
- Tests remain unrun for collective validation. No model or GPU activity occurred.


## 2026-12-08 — Non-interactive CLI model prefix resolution

- Extended model-load name resolution so unique case-insensitive prefixes and exact names resolve to the canonical registered name in interactive, piped, and JSON invocations. Ambiguous prefixes still prompt only in an interactive terminal; JSON and redirected stdin remain prompt-free and pass the unresolved name through for a clear manager error.
- Added regression coverage for unique prefixes in both JSON and non-TTY modes. Corrected the piped-chat output assertion to compare actual newline characters rather than literal backslash-n text.
- No tests, builds, or model/GPU activity were performed; collective validation remains pending.


## 2026-12-08 — Preserve CLI cancellation status during shutdown

- Fixed both one-shot CLI execution and the interactive management shell so an application shutdown error no longer overwrites an already-established Ctrl-C exit status of 130. The shutdown failure remains visible on stderr.
- Added regression coverage for both paths, including the combination of KeyboardInterrupt followed by a failing manager stop.
- No tests, builds, or model/GPU activity were performed; collective validation remains pending.


## 2026-12-08 — Tighten redirected-output control-character test

- Corrected the redirected table-output test so it checks actual carriage-return and ANSI escape characters. The previous assertion strings represented literal backslash sequences and could not detect those terminal controls.
- No runtime code changed. Tests remain unrun for collective validation.



### CLI model-load estimate safety coverage

- Added regression cases proving `model load --estimate` forwards GPU, context, parallel-slot and CPU-thread overrides to the resource estimator.
- Verified at source level that an omitted model name uses the configured default for estimates.
- Added explicit no-load assertions, including rejection of the incompatible `--force --estimate` combination.
- Tests were committed but not executed; collective CLI validation remains pending.



### CLI non-interactive model ambiguity coverage

- Added a regression case proving ambiguous model prefixes do not trigger an input prompt when stdin is not a TTY.
- The unresolved prefix is passed through for the manager's normal non-interactive resolution error.
- Test committed but not executed; collective CLI validation remains pending.


### CLI parser-tree and help consistency coverage

- Added a recursive parser-tree regression check that every leaf command exposes the same `--debug`, `--no-debug`, `--no-color`, and `--quiet` switches.
- Added command-help checks for model-load estimation and the required quoted positional prompt for `run`.
- Tests are committed but have not been executed; collective CLI validation remains pending.


### CLI estimate flag validation order

- Moved the incompatible `--force --estimate` check ahead of model-prefix resolution.
- Invalid estimate combinations now fail before listing models or prompting for an ambiguous prefix, as well as before any estimate/load/wake operation.
- Extended regression coverage to assert that model lookup is not attempted. Test committed but not executed.


### CLI chat prompt interruption status

- Corrected Ctrl-C at the chat input prompt to report `Interrupted.` on stderr and return exit status 130.
- EOF remains a normal chat exit (status 0); interruption during generation retains its existing cooperative-cancellation path.
- Added a regression test proving prompt interruption does not submit an inference request. Test committed but not executed.


## 2026-12-08 — Validate CLI inference token limits

- Added a shared positive-integer parser and applied it to `run --predict` and `chat --predict`.
- Zero and negative generation limits now fail immediately during argparse validation; valid positive values retain their existing defaults and behavior.
- Added parser regression cases for both commands, covering invalid zero/negative values and valid positive values.
- Updated the Priority 3 roadmap and development status. Tests were not run; collective validation remains pending. No model or GPU activity occurred.


## 2026-12-08 — Validate queue cancellation identifiers

- Reused the shared positive-integer parser for `queue cancel`, rejecting zero and negative request IDs before manager startup or cancellation calls.
- Added parser regression coverage for non-positive identifiers; the existing positive integer acceptance remains unchanged.
- Updated the Priority 3 roadmap and development status. Tests were not run; collective validation remains pending. No model or GPU activity occurred.


## 2026-12-08 — Validate CLI worker override boundaries

- Added shared minimum-integer parsing for model-load and resource-estimate overrides. Context size must be at least 512 tokens, while parallel slots and CPU threads must be positive.
- Invalid values now fail during argument parsing, before manager startup or model lookup; the manager's configuration validation remains the authoritative runtime safeguard.
- Added regression cases for invalid values on both commands and for the accepted minimum boundary (512 context, one slot, one thread).
- Tests were not run; collective validation remains pending. No model or GPU activity occurred.


## 2026-12-08 — Keep persistent configuration recovery independent of manager startup

- Changed `config set NAME VALUE --persist` and `config reset NAME...` to operate directly on the validated override file without creating the application manager.
- This preserves a recovery path when an invalid or incompatible saved override prevents normal manager startup. Session-only `config set` still starts the manager and uses its runtime editability, active-worker, queue and schema validation.
- Added regression tests asserting persistent set/reset do not call `run_with_manager`; existing output and persistence tests remain in place.
- Tests were not run; collective validation remains pending. No model or GPU activity occurred.


## 2026-12-08 — Make cache clear feedback explicit

- Clarified `cache clear` help to state that it clears all cached model mappings from RAM.
- The CLI now reports `cleared: true` and the post-clear cache status instead of rendering the manager's `None` return value as the command result.
- Added plain-output and JSON regression cases for the success result and post-clear status.
- Tests were not run; collective validation remains pending. No model or GPU activity occurred.

## 2026-12-08 — Reconcile collective validation failures

- The user's full Python run reported 826 passed and 15 failed. Traced the failures and separated stale assertions/fixtures from implementation defects.
- Made `main()` return argparse's help/error exit code instead of leaking `SystemExit` to in-process callers; command-line exit semantics remain intact.
- Tightened persisted conversation generation-option validation so temperature is finite and within the supported 0–2 range.
- Updated stale regression expectations and fakes for the current conversation schema, non-TTY chat output, model selection, WebUI conversation restoration/progress wiring, lifecycle worker defaults, argparse terminal sizing, and shell invalid-command diagnostics.
- No tests, builds, model loads, or GPU operations were run during this repair pass. The user will rerun the full suite as the next collective validation checkpoint.

## 2026-12-08 — Final two validation fixture corrections

- The next user-run full suite reported 843 passed and 2 failed.
- Updated the config-list test manager to provide the current value for `worker_max_parallel_requests`, which the human-readable renderer correctly displays when present.
- Updated the lifecycle controller fixture so its cache mock returns an empty cached-model inventory by default. This matches the real cache interface used by unload cleanup.
- These are fixture corrections only; production behavior was not changed in this pass.
- No tests, builds, model loads, or GPU operations were run. Awaiting the user's next collective validation run.


## 2026-12-08 — Complete shell built-in Tab completion

- Added the interactive shell's direct `help`, `exit`, and `quit` commands to root-level readline completion. They were handled by the shell loop but absent from argparse, so Tab previously could not discover them.
- Added focused regression assertions for root candidates and prefix matching.
- Tests have not been run; the latest user-run full suite remains 845 passed before this small follow-up. No builds, model loads, inference, or GPU operations were performed.


## 2026-12-08 — Tighten model-management CLI help

- Corrected the model-register help regression assertion to normalize whitespace, so argparse terminal wrapping cannot split a phrase and cause a false failure.
- Clarified MODEL argument labels and descriptions for model info, inspect, default, unload, and unregister. Unload help explicitly distinguishes the active model from the all-resources operation.
- Added focused help-output regression coverage. Tests remain for the user's next collective validation run; no builds, model loads, inference, or GPU operations were performed.


## 2026-12-08 — Continue command-help audit

- Clarified config argument labels and persistence semantics, including JSON-compatible values, persistent overrides, reset behavior, and alternate-file validation.
- Clarified that cache clear releases cached RAM mappings but does not unload an active inference worker or unregister models.
- Labeled run/chat model and token arguments and documented the chat token default in help output.
- Added focused regression coverage for config, cache, run, and chat help. The user's preceding full Python suite passed with 849 tests; this new help slice has not yet been run. No builds, model loads, inference, or GPU operations were performed.


## 2026-12-08 — Harden model path completion edge cases

- Model path completion now preserves the user's typed home-directory prefix while expanding it only for filesystem lookup.
- The completion parser now recognizes model-load path positions after value-taking options such as --gpu, --context, --parallel, and --threads, and avoids offering a second positional path after a model name is already present.
- Registration completion recognizes option ordering and the pending --mmproj value while avoiding a second projector path after its value is complete.
- Added regression coverage for home-prefix preservation and option-aware path positions. Tests remain queued for the next collective run; no builds, model loads, inference, or GPU operations were performed.


## 2026-12-08 — Give interactive model-load progress stronger visual emphasis

- Kept the existing in-place single-line lifecycle updates and added a visible marker plus bold bright-cyan styling on interactive terminals.
- Preserved plain, line-oriented redirected output. The `--no-color` option, the `NO_COLOR` environment variable, and `TERM=dumb` suppress ANSI styling.
- Added regression coverage for colored TTY updates, explicit no-color behavior, and the root usage convention (`vramd [-h] <command> ...`). The usage order is intentional: root `-h` is an option to the root parser; command-specific help follows the command, e.g. `vramd model --help`.
- Tests have not been run; this slice is queued for the next collective validation. No build, model load, inference, or GPU operation was performed.


## 2026-12-08 — Make interactive shell help match prompt behavior

- Root help entered through `help` now displays `usage: vramd> <command> ...`, reflecting that the user is already inside the shell.
- The shell accepts commands with an optional leading `vramd` prefix, so `vramd -h` and `vramd status` work naturally at the prompt.
- Shell help shorthand `-h status` / `--help status` is normalized to `status --help`; this prevents argparse from consuming `-h` as root help and silently ignoring the requested command.
- The standalone executable's argparse usage is unchanged. Added focused normalization and shell-help tests. Tests have not been run; queued for the next collective validation.


## 2026-12-08 — Align queue history identifiers with cancellation

- The human-readable `vramd queue list` summary now labels the numeric scheduler identifier `req_id`, matching the value users pass to `vramd queue cancel`.
- JSON output remains unchanged and retains the full `request_id` field for scripts and API-oriented tooling.
- Updated queue summary regression assertions to lock in the human-readable name. Tests have not been run; they remain queued for the next collective validation session. No builds, model loads, inference, or GPU operations were performed.


## 2026-12-08 — Expose running-request cancellation in the dashboard

- The Monitoring request list and Queue drawer now offer Cancel for both queued and running requests. Running cancellation is explicitly described as cooperative; queued cancellation prevents execution.
- Both actions use the request ID already carried by each rendered request row and share the existing API cancellation route.
- Added dashboard source regression coverage for both states and the request-ID route. Tests have not been run; they remain queued for the next collective validation session. Live-worker cancellation remains part of browser/hardware acceptance. No model loads, inference, or GPU operations were performed.


## 2026-12-08 — Confirm clean collective Python regression baseline

- The user's full local run passed: **859 passed in 111.95s**.
- This confirms the four CLI regression repairs from the preceding pass: cache-clear help wording, chat model-selection help wording, tilde-aware path completion, and the shell-help newline assertion.
- No tests were run remotely, and no builds, model loads, inference, or GPU operations were performed.


## 2026-12-08 — Monitoring refresh accessibility

- The Monitoring refresh path now marks the Monitoring workspace `aria-busy` while its seven-section background/manual refresh is active.
- The manual refresh button is disabled and changes to “Refreshing…” during the operation, then returns to “Refresh now” in `finally`, including partial API failures.
- The polite refresh status announces that monitoring and operational data are being refreshed. Existing independent endpoint handling and stale-data behavior are unchanged.
- Added focused source regression coverage. Not run yet; the user's prior 859-test full Python pass predates this slice. No browser, build, model, or GPU validation was performed.



## 2026-12-08 — Request-level reasoning diagnostics

Monitoring request details now show the scheduler's effective Thinking budget, the backend-reported completion finish reason, and prompt/generated-token usage when those fields are available. This gives the user a direct diagnostic view of whether a reasoning-budgeted request ended by stop/length and how much context/generation it consumed, without copying operational data into persistent conversation history. Missing optional fields remain omitted rather than being presented as zero. A focused source regression test was added. No tests, browser checks, model loads, or GPU operations were run; the earlier 859-test result predates this slice.


The request diagnostic panel also explicitly labels a reasoning-only result as an incomplete outcome when the backend returned reasoning text but no final answer. This avoids presenting a scheduler-level completed transport as a user-facing completed answer. Regression coverage was extended; validation remains pending.


## 2026-12-08 — Missing request token counts remain unavailable

Corrected the Monitoring request usage line so a missing prompt or completion token count is displayed as unavailable independently of the other count. This avoids turning absent backend metadata into a false zero. Added focused regression coverage. No tests or browser checks were run; collective validation remains pending.


## 2026-12-08 — Monitoring polling announcement refinement

Routine Monitoring polling no longer announces every successful refresh through the live status region. Explicit manual refresh still announces its busy and completion states; background polling announces failure/recovery transitions, and identical repeated failures do not retrigger the live region. This reduces assistive-technology noise while retaining operational feedback. Added focused regression coverage. No tests or browser checks were run; collective validation remains pending.


## 2026-12-08 — Treat empty chat completions as incomplete turns

Completed chat results with no non-empty answer text are now classified as incomplete, including cases where no Thinking/reasoning text was emitted. This prevents a blank assistant message from being treated as a successful completed turn. The rule is shared by direct and queued persistence, and request-history restoration now retains the unanswered turn as recoverable. Streaming/non-streaming response metadata and the Chat recovery notice describe the missing final answer; the persistent `/turns` path excludes the unanswered exchange from future model context. Added API and Node regression coverage for empty-result persistence, restoration, and same-conversation follow-up. No tests or browser checks were run; collective validation remains pending.


## 2026-12-08 — Keep prompt overflow distinct from generation exhaustion

The backend's prompt-fit check already detects when the system prompt and latest user message cannot fit the configured context window after older turns are removed. The API now preserves that specific condition as `context_overflow` for streaming and non-streaming Chat, with guidance to shorten the prompt/reduce attachments or adjust context and max-token settings. Persistent conversation outcomes retain the explanation. This remains distinct from a generation that starts but reaches its limit without producing a final answer, which is stored as an incomplete turn. Added API and shared error-guidance regression coverage. No tests or live model checks were run; collective validation remains pending.


## 2026-12-08 — Show empty-answer outcomes in request diagnostics

- Monitoring request details now identify completed chat results with no final answer text as incomplete even when the model emitted no Thinking/reasoning text. The existing reasoning-only wording remains for results that contain Thinking but no answer.
- Added source regression coverage for both diagnostic messages. No tests or browser checks were run; this change is queued for collective validation.

## 2026-12-08: Align dashboard regression assertions with current behavior

- Corrected the incomplete-chat source assertion to reference `_is_incomplete_chat_result`, which classifies every empty final answer as incomplete rather than only reasoning-specific cases.
- Updated the Monitoring usage assertion to match the separate prompt/completion display values, including the `unavailable` fallback for missing counts.
- These were stale test expectations found during the user's targeted dashboard test run; no application behavior change was required.
- The targeted test file has not yet been rerun after this correction. Include it in the next collective validation run.

## 2026-12-08 — Ignore stale conversation-history refreshes

- Added a request-sequence guard to conversation-history refreshes. If refreshes overlap, only the newest response may replace the visible list; an older failure also cannot overwrite the state or notice from a newer request.
- Added a focused source regression test. No tests or browser checks were run; include this slice in the next collective validation session.

## 2026-12-08 — Guard post-completion chat metadata against conversation switches

- The post-completion request that attaches persisted message IDs for Edit/Regenerate now captures the active conversation, chat-load sequence, and history-array identity. It discards the response if any of them changed while the API request was pending.
- This prevents a delayed response for an earlier conversation from assigning its message IDs and actions to a newly opened transcript.
- Added a focused source regression test. No tests or browser checks were run; include both conversation-refresh guards in the next collective validation session.


## 2026-12-08 — Handle all valid SSE line endings

- Updated the browser SSE parser to normalize LF, CRLF and CR line endings, while preserving a trailing CR between stream chunks so a split CRLF pair is not mistaken for two line breaks.
- Applied the same normalization to the response-text fallback path.
- Added regression coverage for CR-only event framing in both streamed and fallback response bodies.
- Tests were not run; include the Node streaming suite in the next collective validation. No browser, model, or GPU checks were performed.


## 2026-12-08 — Complete SSE framing and completion handling

- Corrected CR-only regression fixtures so they exercise actual carriage-return characters rather than literal backslash sequences.
- Added explicit coverage for a CRLF delimiter split across stream chunks.
- Changed the SSE reader to cancel the underlying response body as soon as `[DONE]` arrives. A valid completed response no longer waits for the server or intermediary to close the connection.
- Added a regression test with a deliberately open stream that confirms the reader is cancelled immediately on `[DONE]`.
- Tests were not run; include the Node streaming suite in the next collective validation. No browser, model, or GPU checks were performed.


## 2026-12-08 — Collective regression validation checkpoint

- The user ran the full Python suite: **869 passed in 109.50s**.
- The user ran `tests/test_request_history.js`, `tests/test_streaming.js`, and `tests/test_markdown_renderer.js`: **22 passed, 0 failed**.
- This validates the recent conversation recovery, SSE LF/CRLF/CR framing (including split CRLF chunks), immediate response-reader cancellation after `[DONE]`, and Markdown renderer coverage.
- This remains non-GPU regression evidence. Full application browser acceptance, real terminal interaction, exact loaded-model reasoning-template behavior, and hardware failure injection remain separate acceptance tasks.


## 2026-12-08 — Preserve pending branch prompt on edit cancellation

- Found an edge case in the non-destructive Edit/Regenerate workflow: a branch prompt can be persisted before its first submission so it can be safely resumed after a reload.
- If the user opened Edit on that pending prompt and cancelled, the composer restored the draft but did not restore its read-only state. This allowed the editable composer to diverge from the persisted prompt that the pending branch would actually submit.
- Cancellation now restores `readOnly` according to whether a pending branch turn exists. Added a focused dashboard source regression test. The test has not yet been run; include it in the next collective validation. No inference or GPU activity was performed.


## 2026-12-08 — Pending branch prompt cancellation cleanup

- Removed a duplicate assignment of the composer read-only state in `cancelEditingSavedMessage()`; the cancellation path now applies the pending-branch lock exactly once.
- Tightened the dashboard source regression test to assert the assignment occurs exactly once, preventing accidental duplicate logic from being silently accepted.
- The user has already validated the previous pending-prompt cancellation fix in the 870-test Python suite. This small cleanup and stricter assertion were added afterward and await the next collective validation.


## 2026-12-08 — Lock conversation-history mutations during branch creation

- Audited the non-destructive Edit/Regenerate lifecycle after the pending-prompt cancellation fix.
- Found that conversation switching was already blocked while a branch was being created, but the history sidebar's Rename and Delete actions were not. Deleting the source conversation during branch creation could invalidate the active source or race the branch transaction.
- Added a guard at the conversation-history click boundary so opening, renaming, or deleting conversations is rejected while branch creation is in progress. This complements the existing composer and message-action locks.
- Added a dashboard source regression test asserting the guard precedes both PATCH and DELETE operations. The latest user validation (870 Python / 22 Node) predates this change; include it in the next collective run.


## 2026-12-08 — Protect unsaved prompt edits from New Chat/Clear Chat

- The Edit/Regenerate audit found that selecting New Chat or Clear Chat during an active saved-prompt edit could silently clear the unsaved replacement text and exit edit mode.
- `resetCurrentChat()` now refuses to reset while `editingConversationMessage` exists and directs the user to finish or explicitly cancel the edit first. This matches the existing conversation-switch guard and keeps the original prompt untouched.
- Added a dashboard source regression test verifying the guard occurs before edit state is cleared.
- This test and the branch-history mutation guard test were added after the user's 870-Python/22-Node validation and await the next collective run.


## 2026-12-08 — Serialize chat submission and model lifecycle operations

- A further concurrency audit found that Chat/Edit/Regenerate could start while a model load, unload, or worker recovery action was active. Conversely, model lifecycle actions could be started while a conversation branch was being created.
- Chat submission and branch creation now refuse to start during a model state-changing operation (load, unload, unregister, projector reassociation, or retained-worker recovery), while read-only inspect/estimate and default selection do not unnecessarily block Chat. Model-list actions, top-bar unload, and retained-worker recovery refuse to start while branch creation is in progress.
- Added dashboard source regression coverage for both directions of the lock. The test is authored but not run; include it with the other post-870 changes in the next collective validation.
## 2026-12-08 — Preserve conversation restores across rejected resets

- The New Chat reset path previously advanced the conversation-load sequence and cleared its pending flag before checking whether an active chat response or attachment read would reject the reset. A rejected reset could therefore invalidate an unrelated in-progress conversation restore.
- Reset validation now runs first. Only after all blocking conditions pass does New Chat intentionally supersede a pending restore and clear the pending flag.
- Active-conversation deletion is also blocked while a chat request, conversation restore, or attachment read is active. This prevents deletion from racing persistence or causing the post-delete reset to cancel a different conversation's restore.
Active-conversation deletion also refuses to proceed while a saved-prompt edit is open, avoiding deletion followed by a reset refusal that would strand the composer on a deleted conversation.
- Added source regression assertions for both guard orderings. These tests have not been run and await the next collective validation; no browser, model, or GPU checks were performed.


## 2026-12-08 — Reconcile full-suite assertion failures

- The user's full Python run reported **875 passed and 3 failed**. The failures were stale assertions: the static-asset test expected an obsolete combined model-action guard, and two database tests still expected schema version 3 after the schema-v4 fingerprint migration.
- Updated the static-asset test to assert the current separate missing-button, branch-operation, and model-action guards. Updated both database expectations to schema version 4.
- The user reran the three affected tests: **3 passed in 4.19s**.
- This is focused confirmation only; the full Python suite has not yet been rerun after these test corrections. No production code, browser, model, or GPU behavior changed in this repair.


## 2026-12-08 — Cover pending branch submission recovery

- Extended the saved-but-unsubmitted branch prompt audit into the Chat submit path.
- Added dashboard source regressions asserting that a branch prompt, its attachments, and its read-only composer state are restored when submission fails before persistence; once the request is durably submitted, the pending marker and queued attachment state are cleared so they cannot be sent again on the next turn.
- These tests are authored but have not been run. No production code, browser, model, or GPU behavior changed.


## 2026-12-09 — Consolidate acceptance campaign and retire temporary runbook

- Consolidated the validation campaign's durable outcomes into `docs/DEVELOPMENT_STATUS.md` and refreshed active priorities in `docs/ROADMAP.md`. The temporary session execution checklist was a working aid, not a maintained project specification, and has been retired after this reconciliation.
- Automated regression: **889 Python tests passed** and **43 Node tests passed**; Python compileall, CLI help, configuration validation, and read-only JSON smoke checks passed. The focused deterministic MTMD recovery/lifecycle groups passed **121 tests**. Full interactive CLI/TTY acceptance passed, including completion/history, permissions, Ctrl-C recovery, and piped output.
- P4 live runtime: Qwen3.5 + matching BF16 mmproj loaded at 22/33 GPU layers, completed multimodal inference after manager-controlled SLEEP/WAKE and MTMD reconstruction, and unloaded cleanly. However, llama.cpp device-wide phase telemetry reached **3683.92 MiB used / 411.95 MiB free**, crossing the configured 512 MiB reserve by **100.05 MiB**. The one-second external sampler reported a materially lower peak, leaving a telemetry/admission discrepancy unresolved. Two exact-text requests returned `.` instead of `OK`. P4 measured admission remains **not accepted**; text-response correctness failed in this live run.
- P5 allocator separation passed at compiled source-path and representative runtime level: the CUDA backend was compiled with `GGML_CUDA_NO_POOL_VMM`, the selector routes ordinary temporary allocations through `ggml_cuda_pool_leg`, model-weight VMM remained enabled, representative inference/SLEEP/WAKE ran on the linked server, and the three targeted VMM CTests passed **3/3**. No per-allocation runtime trace was available.
- WebUI browser acceptance remains partial. The pre-redesign UI did not reliably create distinct conversations through New Chat/history, and unsubmitted draft text plus selected image attachment state were lost on refresh. Retest against the redesigned UI. Library/PDF browser acceptance remains deferred by user choice.
- The user's local `config/default.toml` values (`max_vram_mb = 4000`, `automatic_budget = false`, `minimum_free_vram_mb = 0`, `api.enabled = true`) were preserved. The live runtime test ended with normal unload and process cleanup.


## 2026-12-09 — WebUI redesign: first shell and History slice

- Began implementation from `docs/WEBUI_DESIGN_TEMP.md` on `vmm-sleep-wake`.
- Added a dedicated History workspace and moved the conversation list out of the persistent navigation sidebar.
- Added a Chat navigation destination and made Chat the initial view on each fresh page load, rather than restoring the previously selected page from local storage.
- Added a New Chat action within History while retaining the sidebar New Chat action.
- Removed the long technical capability/limitations paragraph from the main Chat workspace.
- Updated the browser shell files: `vramd/web/index.html`, `vramd/web/app.js`, and `vramd/web/style.css`.
- Source changes are committed; no automated tests, browser acceptance, builds, model loads, or GPU operations were run. Browser acceptance is pending.


## 2026-12-09 — Complete WebUI redesign and reconcile design documentation

- Completed the WebUI redesign on `vmm-sleep-wake`, including the Chat-first shell, persistent expandable navigation, separate History and New Chat, tabbed Chat Configure panel, centered Settings modal, contextual Monitoring drawer, distinct Models Registry/Load and Tools/Plugins destinations, and the final Library/image and draft-recovery refinements.
- Applied the final usability corrections: Settings category navigation shares one selector, Runtime settings are hidden from Advanced and API categories, and persistent runtime-default saving is positioned at the bottom of the Runtime settings form.
- The user reports that the visual/interaction review and necessary tests were completed in the dedicated 2026-12-09 session. This is recorded as user-reported acceptance; no additional browser tests, builds, or local commands were run during this documentation reconciliation, and no new numeric test result is claimed.
- Reconciled the settled design, scope boundaries, and unsupported API capabilities into `docs/DEVELOPMENT_STATUS.md` and `docs/ROADMAP.md`.
- Retired `docs/WEBUI_DESIGN_TEMP.md` after reconciliation. The canonical documentation now owns the settled product behavior, implementation status, validation boundaries, and remaining work.
- The CLI redesign and full interactive CLI/TTY acceptance remain recorded as complete in the existing status and roadmap entries. The latest consolidated automated baseline remains 889 Python / 43 Node tests; it is not relabeled as a post-WebUI-redesign run.
- No source code, backend behavior, API contract, user configuration, model, or GPU state was changed in this documentation closeout.


## 2026-12-11 — Reconcile and retire WebUI follow-up working notes

- Reconciled `docs/WEBUI_FOLLOWUP_FIXES_TEMP.md` and `docs/WEBUI_FOLLOWUP_ISSUES_TEMP.md` into the permanent development status and roadmap.
- Recorded the completed and user-accepted WebUI follow-up scope: queue-backed chat and Retry/Continue, drafts and Current/Recent sidebar behavior, History preview, rename and chat-header identity, persisted generation metadata, composer activity, Settings/Registry refinements, compact dialogs, model-specific projector selection/matching, top-bar status, Inspect/Resource Preflight close behavior, and resident-versus-awake model actions.
- Corrected stale pending wording: user-confirmed browser checks are treated as accepted, rather than left unchecked because the checklist had not been updated. The user clarified that the observed two-model-loaded limitation on their computer is not a betterVRAMd application defect; it is excluded from the app issue list.
- Recorded the user's latest full regression results: `.venv/bin/python -m pytest -q` — **968 passed in 127.78s**; `node --test tests/*.js` — **95 passed, 0 failed** across eight JavaScript test files.
- Kept genuine deferred scope separate: executable Tools/Plugins and external integrations require future design/security work; Library/PDF browser acceptance remains deferred by user choice; real-runtime hardware/concurrency stress is not implied by browser or automated regression acceptance.
- Updated `DEVELOPMENT_STATUS.md` and `ROADMAP.md` as the canonical sources, then deleted both temporary WebUI follow-up files. No application source code or runtime behavior changed in this documentation closeout.



## 2026-12-11 — CLI and WebUI visual closeout; full regression green

- The user explicitly confirmed that both the CLI and WebUI are now visually clean, consistent, and appealing to the user. Their visual/presentation work is accepted and closed; do not reopen visual polish without a concrete regression or a new request.
- CLI interactive TTY acceptance remains PASS, including command dispatch, help, Tab completion, Up-arrow history, protected history files/directories, Ctrl-C recovery, and piped/non-TTY output. WebUI redesign and follow-up browser interactions remain accepted, including queue-backed chat, Continue/Retry, transcript refresh, History/sidebar behavior, Registry/projector selection, Settings feedback, and model-operation panels.
- The user's latest full Python regression run passed **990 tests in 118.60s**. The complete Node suite passed **95 tests, 0 failed, 0 skipped**.
- This supersedes the earlier 968 Python / 95 Node result as the latest automated baseline. It does not close P4 live measured-memory admission, imply all hardware stress scenarios have passed, or change the user's explicit deferral of Library/PDF browser acceptance.
- Updated `DEVELOPMENT_STATUS.md` and `ROADMAP.md` as the canonical status and priority sources. No application source code or runtime behavior changed in this documentation update.


## 2026-12-11 — P0 chat completion safety and recovery closeout

- The user ran the complete Python suite: .venv/bin/python -m pytest -q — **1,030 passed in 132.56s**.
- The user ran the complete JavaScript suite: node --test tests/*.js — **96 passed, 0 failed, 0 skipped, 0 cancelled**.
- The focused projector persistence regression passed **2/2** after the metadata-inspection exception handling fix.
- Added deterministic Mock Runtime manager/API coverage for three template capability profiles: reasoning plus reasoning-budget support; reasoning without budget support; and no reasoning channel with final-only fallback.
- Added a real-manager/API persistence regression for a reasoning-only completion ending at the generation limit. It is stored as incomplete, retains reasoning, and does not appear as a successful blank final answer.
- The user confirmed that real inference testing had already been performed and that exact behaviour depends on the model/template. No additional live inference or GPU test was requested or required for P0 closure.
- Closed P0. The Mock Runtime tests establish orchestration and safe capability handling, not the llama.cpp token sampler or universal behaviour across model templates.
- Updated ROADMAP.md, DEVELOPMENT_STATUS.md, and CHAT_REASONING_BUDGET.md to record the acceptance evidence and the current full-suite baseline.
- Next active priority: P2 Monitoring operational browser acceptance. P4 measured-memory admission remains separately blocked; no GPU retest is scheduled.


## 2026-12-11 — Monitoring telemetry and real lifecycle acceptance

- The user manually checked the real runtime in the WebUI: initial telemetry arrived after a delay; RAM/VRAM updated at startup and after model load; SLEEP moved the reported allocation from VRAM to RAM; WAKE moved it back; and unload was exercised.
- The user explicitly classified the host freeze observed during unload as a longstanding Windows/driver/Optimus environment issue, not a betterVRAMd defect. It is not tracked as an application bug and will not be pursued as an app regression.
- CPU utilization is unavailable by design because the current API does not expose it.
- The user reported **37/37** focused WebUI JavaScript tests passing. Coverage includes the Monitoring Workers no-awake-model summary, full refresh on Monitoring entry, and refresh behavior independent of request-history pagination.
- Updated the Priority 2 acceptance boundary: live RAM/VRAM transition behavior is accepted; first-response delay is noted; runtime overview/per-worker diagnostics, manual refresh across sections, request diagnostic-context preservation, and stale/unavailable/error recovery remain for browser acceptance.
- No source code, model configuration, or GPU behavior was changed during this documentation update.


## 2026-12-11 — Request diagnostics browser acceptance

- The user inspected Monitoring → Requests and confirmed that Request details are readable and contain the expected diagnostic information for both completed and failed mock requests.
- Confirmed fields include request identity/model/status/phase/timestamps/runtime, input, generation options, effective Thinking budget, finish reason, prompt/generated-token usage, reasoning trace, output, and actionable preflight failure text. The failed projector/model compatibility check correctly explains the dimension mismatch and the supported `--force` override while retaining the VRAM/RAM safety checks.
- The user also confirmed the request details remained available across refreshed request-list entries, including multiple requests belonging to the same conversation turn.
- Increased Request details typography to 13px with improved contrast, spacing, padding, and expanded-state accent.
- The focused dashboard feedback suite passed **60 tests in 0.91s** after correcting two obsolete source assertions and adding typography regression checks.
- Priority 2 request-detail visibility and refresh-context acceptance is **PASS**. Remaining browser acceptance is limited to the runtime overview/per-worker diagnostics, manual refresh across Monitoring sections, and stale/unavailable/endpoint-error telemetry recovery.
- No real model load, inference, or GPU operation was part of this check.

## 2026-12-11 — Record Manage → Advanced input focus regression

- The user reported that text inputs under Models → Manage → Advanced lose focus whenever the page's automatic refresh runs. This interrupts typing and makes longer values frustrating to enter.
- Added a focused WebUI follow-up to the active roadmap and development status. This is a concrete interaction regression, not a reopening of the accepted visual redesign.
- Required fix: background refreshes must not replace/re-render the focused input, reset its caret/selection, or discard its in-progress value; normal model/runtime information must continue refreshing.
- Acceptance: keep an Advanced text field focused across an automatic refresh, continue typing without interruption, verify caret/value preservation, and confirm refreshed model/runtime information remains current.
- No source code or runtime behavior changed in this documentation update.

## 2026-12-11 — Record WebUI workspace loading performance regression

- The user reported that after opening the site, Monitoring, Settings, and Models can take several minutes to load/become usable, whereas this was faster previously.
- Added a focused performance investigation to the active roadmap and development status. The cause is not yet known and must be measured rather than guessed.
- Investigation scope: distinguish API/server readiness, frontend bootstrap, endpoint latency, sequential versus parallel workspace requests, background polling contention, and expensive backend model/registry/resource enumeration. Capture cold-open and per-endpoint timings through each workspace becoming usable.
- Acceptance: prompt Chat/navigation responsiveness; Monitoring, Settings, and Models become usable within a measured and agreed short interval; independent workspaces are not blocked by unrelated slow endpoints; background polling does not starve initial loads; loading/error/stale states remain accurate.
- This is separate from the Manage → Advanced input-focus regression and does not reopen the accepted visual redesign. No source code or runtime behavior changed in this documentation update.

## 2026-12-11 — Move model preparation into backend startup

- Investigated the slow initial WebUI workspace load using the user's DEBUG access-log timestamps and the API/manager/frontend call paths.
- Identified the lock-contention path: initial model-list and model-discovery calls could perform GGUF/projector inspection and directory discovery while holding the manager operation lock. The threaded HTTP server therefore did not guarantee independent endpoint progress.
- Moved registered-model metadata preparation and configured-directory discovery into VRAMDManager.start(), before the API listener is exposed. Startup now reports runtime-service startup, registry size, per-model inspection progress, directory discovery, projector checks, and readiness through normal INFO logs.
- Cached compatibility information and discovered candidate records for lightweight WebUI reads. Discovered files remain candidates only; they are not automatically registered. Explicit inspection/projector preview and scans of alternate directories remain available.
- Added focused regression coverage for prepared registered/discovered projector metadata and updated the persistence test for the deferred not_checked state before startup preparation.
- Commits: c331696 (startup preparation), b13b7da and 91122de (keep cache aligned with registry/projector associations), a779032 and 08f0d34 (focused tests/cache-read assertion), 9e160eb and f9513c7 (metadata-free ordinary WebUI reads).
- Validation status: source changes and tests are committed; local tests and cold-start/browser timing have not yet been run. Do not mark the performance issue accepted until the user runs the focused test and confirms the real startup/WebUI behavior.


## 2026-12-11 — Validate startup preparation; plan persistent registered metadata

- The user ran `.venv/bin/python -m pytest tests/test_manager_projector_persistence.py -q`: **3 passed in 0.48s**. The test fixture was corrected to use a supported quantisation suffix (`q4_k_m`) so automatic projector matching pairs the intended model/projector filenames.
- The user cold-started the real backend. Startup began at 22:36:52 and reported readiness at 22:37:35 after preparing **4 registered models** and **3 discovered candidates**. Progress was visible through normal INFO logs, without requiring DEBUG.
- The user confirmed that the previous multi-minute delays when opening/using WebUI workspaces no longer occur. Backend startup preparation is therefore recorded as user-validated; the intentional metadata/discovery cost is paid before the API listener becomes available rather than during WebUI navigation.
- The user proposed the next optimization: persist metadata for registered models because registration already establishes that information. Planned design: store inspected model metadata and model/projector compatibility with registry state; validate cached records using lightweight fingerprints (resolved path, size, modification time) for both model and projector; reuse unchanged records; re-inspect changed or missing/legacy records; refresh on registration/projector reassociation; and provide explicit forced reinspection. Discovered-but-unregistered candidates remain separate. Cached structural compatibility must not be represented as proof of runtime compatibility.
- Planned regression coverage: cache hit without full GGUF parse, model-file change, projector-file change, missing/legacy metadata, projector reassociation, and forced refresh. This is a planned improvement only; no persistent-metadata implementation or validation is claimed yet.
- Updated `ROADMAP.md` and `DEVELOPMENT_STATUS.md` to record the accepted startup work and the next metadata-persistence task.


## 2026-12-11 — Refine registered metadata persistence strategy

- The user agreed to use SHA-256 to establish the content identity of each model at registration, shifting the expensive full-file hash from application startup to the registration operation.
- Decision for this local application: do not hash every multi-gigabyte registered model on every startup. Persist SHA-256 with the inspected metadata, then use resolved path, file size, and modification time as the ordinary startup fingerprint. An unchanged fingerprint reuses cached metadata immediately. If the fingerprint changes, calculate SHA-256: if content still matches, refresh the lightweight fingerprint and reuse metadata; if content differs, re-inspect and update the record.
- Track model and projector fingerprints/hashes independently. Include an explicit forced-verification/reinspection path for cases where the user wants a full content check regardless of the lightweight fingerprint.
- This deliberately accepts that a local file whose contents change while preserving both size and modification time may not be detected by the default fast path. The trade-off is appropriate for the trusted local-app workflow; forced verification remains available. Cached structural compatibility is still not proof of runtime compatibility, and discovered-but-unregistered candidates remain separate from registration.
- This is a design decision only. Persistence, hashing, invalidation, and regression coverage have not yet been implemented.

## 2026-12-12 — Implement persistent registered-model metadata

- Registration now inspects the main GGUF and any associated projector before persisting the model. An inspection failure rejects registration; placeholder or malformed .gguf files cannot enter through the manager's public registration path.
- Extended each registry model entry with a separate persisted inspection record, keeping the potentially large tensor/metadata payload out of ordinary model-list and ModelInfo responses. Existing manifest version 1 entries remain readable; records missing inspection data are treated as legacy and upgraded during startup preparation.
- Each model/projector record stores resolved path, size, nanosecond modification time, SHA-256, and inspected metadata. Model and projector identities are tracked independently.
- Ordinary startup uses the lightweight fingerprint as a cache hit and does not hash or parse unchanged files. A changed fingerprint triggers SHA-256; matching content refreshes the fingerprint and reuses metadata, while changed content is re-inspected and saved.
- Projector reassociation reuses verified model metadata, inspects and hashes the new projector, recomputes structural compatibility, and persists the new association record. Forced verification/reinspection is exposed through manager.inspect_model(name, force=True) and GET /v1/models/{name}/inspect?force=true.
- Added focused tests for strict registration, persisted metadata/hash restoration, unchanged cache hits, fingerprint changes with matching hashes, changed content, forced reinspection, and projector association. Updated the existing projector-persistence test fixture to mock GGUF inspection because it intentionally uses placeholder bytes.
- Commits: registry persistence a3b4684; registration/startup verification 1cd0195; manager force option 6bc3b90; projector reassociation cache reuse ad6748e; API force option 2c45a05; projector test fixture 9afaac6; focused metadata tests 7a961ba; atomic registry inspection persistence a90f28e, bffc118, and 2ade1cc; legacy/projector-change tests 1c8b483; manager compatibility-cache refresh ff7de3c and d2e92c5; API/manager default-call compatibility 373d54b and 208276b; path validation 1194e6e; registry-backed manager status 8f60549; final compatibility/delegation fixes ff7de3c and 208276b; documentation reconciliation e31d4b0, f0ca7b4, a7026a9, a330979, and 342e34c.
- Validation boundary: source and tests are committed, but no local Python tests, full regression, real model registration, or cold-start timing have been run for this change. Treat implementation as committed and validation pending.

## 2026-12-12 — Validate persistent metadata cache and record Registry follow-ups

- The user ran the focused metadata-persistence/projector regression suite: **115 passed**.
- First real startup with 4 legacy registered models began at 08:37:52 and reported readiness at 08:43:08 (approximately **5m16s**). This is the expected one-time migration path: missing inspection metadata was prepared and persisted before API readiness.
- Second startup with the same 4 registrations began at 08:44:22 and reported readiness at 08:44:23 (approximately **1s**).
- Third startup, after registering a fifth model, began at 08:46:29 and reported readiness at the same second (approximately **1s**).
- The user confirmed the WebUI opens without delay. API readiness follows registry preparation and configured-directory discovery in all observed runs.
- The fast restarts strongly indicate persisted metadata reuse. However, the logs still say `inspecting registered model metadata` for every entry, including on the fast starts. Add explicit cache-hit/miss/invalidation outcomes so logs distinguish cache reuse from actual GGUF reads. A deliberate live-file-change/reinspection validation remains outstanding.
- New Registry follow-ups reported: Registry must list every registered model regardless of configured discovery directory; Manage needs an unregister action; both WebUI and CLI must show registration progress while GGUF inspection/SHA preparation runs.
- Added [WEBUI_FOLLOWUP_ISSUES_TEMP.md](WEBUI_FOLLOWUP_ISSUES_TEMP.md) to track these items and cache diagnostics. No application source code changed in this documentation update.


## 2026-12-12 — Reconcile registration and CLI follow-up closeout

- Reconciled the current Development Status and Roadmap: Registry now owns registration/unregistration and lists all registered models independently of the discovery directory; registration progress is visible in both WebUI and CLI. The obsolete wording that placed unregister in Manage was removed.
- Recorded persistent registered-model metadata as user-validated: the focused metadata/projector regression suite passed **115 tests**; the first startup migrated 4 legacy registrations in approximately 5m16s, while the next two starts (4 unchanged registrations, then 5 registrations) each completed in approximately 1 second. The user confirmed the WebUI opens without delay.
- Kept the remaining metadata follow-ups explicit: distinguish cache hits/misses/invalidation in startup logs and perform a deliberate live file-change/reinspection check.
- The user pulled the CLI shell-completion changes, ran `.venv/bin/python -m pytest tests/test_cli_shell.py -q` (**24 passed in 0.66s**), and confirmed live WSL Tab completion for absolute filesystem paths, nested paths, and model/projector discovery. Choosing 0 in the registration chooser displayed `Cancelled.` and returned cleanly to the shell.
- Shared CLI cancellation handling had already passed its focused suite (**25 passed**) and was manually confirmed for register/unregister cancellation. No model load, inference, build, or GPU operation was involved in this CLI acceptance.
- Deleted `docs/WEBUI_FOLLOWUP_ISSUES_TEMP.md` after reconciling its durable outcomes into the canonical docs (commit `433824e`). Updated `DEVELOPMENT_STATUS.md` and `ROADMAP.md` to remove the stale tracker reference and correct the acceptance states.
- Next active technical work remains P4: source-trace llama.cpp CUDA allocation paths before deciding whether any further runtime instrumentation or GPU diagnostic is warranted.


## 2026-12-12 — Begin P4 CUDA allocation source audit

- Audited the matching `napolonia/llama.cpp` `bettervramd-vmm` branch without building or running a model.
- Confirmed the legacy pool stats are not a device-wide allocation trace. `ggml_cuda_pool_leg::log_stats()` reports only allocations/reuse/frees routed through that pool. `new_pool_for_device()` can instead select the debug pool (`GGML_CUDA_POOL_DEBUG`), the temporary VMM pool when compiled/enabled, or the legacy pool. The recorded build flag `GGML_CUDA_NO_POOL_VMM` excludes the temporary VMM-pool branch; it does not disable the separate model-weight VMM buffer type.
- Confirmed ordinary CUDA backend buffer allocation uses `ggml_backend_cuda_buffer_type_alloc_buffer()`, which routes to `ggml_cuda_device_malloc()` unless that buffer type explicitly selects the separate VMM buffer path. These allocations are outside the legacy temporary-pool counters.
- Confirmed `ggml_backend_cuda_context::cublas_handle()` allocates a cuBLAS workspace directly with `cudaMalloc` and registers it with `cublasSetWorkspace`. On the recorded GTX 1050 / Pascal path the configured workspace size is 4 MiB per initialized stream handle. This is also outside the temporary-pool counters. Pinned host allocations use `cudaMallocHost` and are not device VRAM allocations.
- Confirmed the quantized MMVQ and MMQ paths explicitly allocate temporary activation/quantization scratch through `ggml_cuda_pool_alloc`. In particular, MMVQ is eligible for small batches (up to 8 columns) and includes a pooled Q8_1 scratch allocation. Therefore, the lack of all pool-stat lines from the prior quantized-model inference is not yet explained by the existence of direct allocations alone.
- Current conclusion: pool stats cannot reconcile total CUDA/NVML usage by themselves; direct backend buffers, separate VMM mappings, cuBLAS workspaces, and CUDA/library internal allocations must be accounted for separately. The specific absence of temporary-pool events remains unresolved.
- Next source-only checks: establish the actual pool selected in the worker (including whether `GGML_CUDA_POOL_DEBUG` is set), confirm the loaded backend's compile path, and trace the tested model's actual MMVQ/MMQ/cuBLAS dispatch. Only then decide whether a narrow runtime diagnostic is needed. No build, inference, model load, or GPU operation was performed.


## 2026-12-12 — Continue P4 pool-stat source audit

- Continued the matching llama.cpp `bettervramd-vmm` source audit; no build, model load, inference, or GPU operation was performed.
- Confirmed `ggml_cuda_pool_leg::log_stats()` is called on fresh allocations, reused allocations, and frees. A pool destructor/shutdown event is not required for stats to appear, so this does not explain the earlier absence of all lines.
- Confirmed `GGML_CUDA_POOL_DEBUG` is read once and, when nonzero, selects `ggml_cuda_pool_debug` before the legacy pool. The debug pool uses direct `cudaMalloc`/`cudaFree` and emits no pool stats. The prior worker's effective value was not recorded; this is the leading explanation to verify, not a proven cause.
- Inspected betterVRAMd worker startup: `vramd/worker/process.py` copies the API process environment with `os.environ.copy()` before adding worker-specific `VRAMD_*` variables. Therefore `GGML_CUDA_POOL_DEBUG` would propagate if set in the API process; its value during the earlier run is not recorded.
- With the recorded `GGML_CUDA_NO_POOL_VMM` build, the temporary VMM pool selector is excluded. The relevant pool-selection distinction is therefore debug pool versus legacy pool.
- On SM 6.1, the few-row MMQ path is unavailable because its NVIDIA implementation requires Ampere MMA. Quantized small-batch decode can select MMVQ, whose implementation allocates Q8_1 scratch through `ggml_cuda_pool_alloc`. Exact dispatch for the previous model run remains unproven without tensor-type and batch-dimension evidence.
- Updated `docs/P4_VRAM_AUDIT_TEMP.md` with completed checks and the remaining diagnostic design. Updated the P4 roadmap entry with the durable conclusions.
- Next: if no saved launch evidence identifies `GGML_CUDA_POOL_DEBUG`, propose a narrowly scoped, user-approved runtime diagnostic that reports the selected pool and first-use matmul path/dimensions alongside synchronized CUDA phase readings. No hardware action is requested yet.


## 2026-12-12 — P4 source audit: pool selection and dispatch

- Re-read the P4 temporary ledger and rechecked the matching llama.cpp branch. `bettervramd-vmm` points to `eb8aa951d36f92e96a35959eb912ff96b0f4d62e`; source inspection below is against that exact revision.
- Inspected `ggml/src/ggml-cuda/ggml-cuda.cu`: `ggml_cuda_pool_leg::log_stats()` is called on fresh allocations, reuse, and frees. It does not depend on pool destruction. `GGML_CUDA_POOL_DEBUG` selects `ggml_cuda_pool_debug` before the other pool choices; that debug pool allocates/frees directly with CUDA and emits no pool stats.
- Inspected `ggml/src/ggml-cuda/CMakeLists.txt`: `GGML_CUDA_NO_POOL_VMM` and `GGML_CUDA_NO_VMM` are independent compile definitions. The recorded build's former flag excludes only the temporary VMM pool branch; it does not disable model-weight VMM.
- Inspected `ggml_cuda_mul_mat()` dispatch. The early cuBLAS fallback guards precede MMVF/MMF and quantized dispatch. On SM 6.1, MMQ-few is unavailable; eligible quantized small-batch work can select MMVQ, which uses pooled Q8_1 scratch. Exact path in the previous Qwen inference cannot be proven without the actual tensor types/dimensions and route telemetry.
- Inspected `vramd/worker/process.py`: worker startup copies `os.environ`, so `GGML_CUDA_POOL_DEBUG` set in the API environment would propagate. The value during the earlier run was not saved.
- Rechecked that the GitHub source revision does not establish the exact loaded binary hash or runtime CMake cache. The previous test only recorded that the mapped worker library matched the built file on disk. A future approved local diagnostic should read the existing CMake cache and mapped library identity without rebuilding.
- Designed, but did not implement or run, a minimal opt-in diagnostic: report selected pool at `new_pool_for_device()`; report first-use route/type/batch dimensions at central `ggml_cuda_mul_mat()`; retain existing synchronized CUDA phase samples and correlate them with external NVML timestamps. Do not add per-matmul synchronization or alter allocator/admission policy.
- Updated `docs/P4_VRAM_AUDIT_TEMP.md` and the P4 roadmap entry. No build, model load, inference, or GPU operation was performed.
- Next: consult any saved prior launch evidence for `GGML_CUDA_POOL_DEBUG`. If unavailable, ask for approval before implementing the diagnostic or scheduling any hardware validation.


## 2026-12-12 — P4 separate exact-text response source trace

- Inspected `vramd/inference/llama_cpp.py::_generate_chat_completion()`. In streaming mode, each non-empty string `delta.content` is appended verbatim to the accumulated response and emitted verbatim. In non-streaming mode, `message.content` is returned without trimming or rewriting. This layer does not explain a lone `.` response by itself.
- The streaming parser consumes complete SSE events separated by blank lines. It does not process a final unterminated event remaining in its buffer after the request returns. Whether this matters depends on the exact response framing; no prior raw SSE trace was preserved, so it is only a check, not a diagnosed cause.
- Continued the exact-text source trace into `vramd/api/server.py`: `_stream_completion()` forwards content deltas into SSE `delta.content` without punctuation rewriting, and `_is_incomplete_chat_result()` treats only empty/whitespace text as incomplete. Thus `.` is accepted as a completed answer at the API layer. The likely source is upstream model output or prompt/template behavior, but without the raw llama.cpp SSE event that remains unproven. The final unterminated SSE-buffer case also remains to inspect.
- Updated the P4 temporary ledger to keep this symptom separate from VRAM accounting. Next source-only step is to trace worker IPC and API delivery to determine whether the period was already present in llama.cpp's content delta or introduced later. No runtime request was made.


## 2026-12-12 — P4 opt-in CUDA path diagnostics implemented

- User approved implementation of the source-only diagnostics in the llama.cpp fork. No build, model load, inference, or GPU diagnostics were authorized or performed.
- Updated `napolonia/llama.cpp`, branch `bettervramd-vmm`, in `ggml/src/ggml-cuda/ggml-cuda.cu`. Current fork head: `8b9a6b72fff7423fefe560546509c08be8a82f83`.
- Added opt-in `GGML_CUDA_PATH_STATS=1` pool-selection logging in `ggml_backend_cuda_context::new_pool_for_device()`: logical/physical device, stream, selected implementation (debug, temporary VMM, legacy), compute capability, relevant compile-time switches, and effective pool-debug/pool-stats flags. It logs each pool construction.
- Added first-use-per-route/per-logical-device dispatch logging at central `ggml_cuda_mul_mat()`: FWHT prepass, early cuBLAS fallback, MMVF, transposed MMVF, MMF, MMVQ, MMQ-few, MMQ, FP8, and final cuBLAS. Records include compute capability, source/destination tensor types and dimensions, and early-fallback reason.
- The new flag is disabled by default. It does not change pool selection, model-weight VMM, allocation policy, admission logic, or the 512 MiB reserve. No per-operation synchronization was added. Existing `GGML_CUDA_POOL_STATS` remains a separate pool-local counter.
- Reviewed the resulting source snippets and GitHub compare: only `ggml/src/ggml-cuda/ggml-cuda.cu` changed in the four-commit implementation sequence (103 additions, 9 deletions). This was source review only, not compilation verification. The opt-in flag is cached on first use to avoid repeated environment lookups in the matmul hot path.
- Refined the CUDA/NVML investigation using the user's Google findings. PyTorch's active/reserved allocator layers do not directly map to llama.cpp. The prior comparison had CUDA reporting about 514 MiB less free memory than the one-second NVML sample; generic CUDA-context overhead alone does not explain that direction. Keep the discrepancy unresolved.
- Added a controlled comparison sequence for the next separately approved hardware window: idle NVML/device-process baseline; after CUDA context initialization; after model/projector load; after synchronized inference/MTMD encode; after sleep; and after unload/worker shutdown. Align timestamps and device identity, capture process usage where available, and inspect existing CMake cache plus mapped worker-library path/hash before interpreting compile switches.
- Updated `docs/P4_VRAM_AUDIT_TEMP.md` and the P4 section of `docs/ROADMAP.md`. The 512 MiB reserve and admission policy remain unchanged.
- Next: source diagnostic compilation and runtime validation require separate explicit approval and an idle-GPU window. P4 remains open until repeatable live measurements demonstrate reserve compliance.

## 2026-12-12 — P4 verify CUDA malloc debug and backend logging suggestions

- Re-read the P4 ledger, confirmed the matching `napolonia/llama.cpp` branch head is `8b9a6b72fff7423fefe560546509c08be8a82f83`, and inspected only the new Google-suggested diagnostics. No build, model load, inference, or GPU diagnostics were performed.
- Confirmed `DEBUG_CUDA_MALLOC` exists as compile-time guarded code in `ggml/src/ggml-cuda/ggml-cuda.cu`. In the legacy pool it logs only after a fresh allocation: cached/free entry count, largest cached/free block, current retained pool capacity, and current request. It is not a peak-memory counter and does not report every allocator event. The separate VMM-pool printf blocks are not used by the recorded `GGML_CUDA_NO_POOL_VMM=ON` temporary-pool configuration.
- The macro is in a CUDA `.cu` translation unit. A CUDA-target compile definition is the reliable enablement method; do not assume a definition placed only in `CMAKE_CXX_FLAGS` reaches NVCC's preprocessing stage. This was not build-tested.
- Could not find `GGML_BACKEND_LOG_LEVEL` in the inspected fork sources. The common llama.cpp logger uses `-lv` / `--log-verbosity` or `LLAMA_ARG_LOG_VERBOSITY`, with debug level 5. Backend `GGML_LOG_DEBUG` messages pass through the configured GGML logger callback and can be filtered by the common logger threshold.
- Verbose backend output may help expose scheduler graph/node information and selected pool failure/cache-flush messages, but it is not a complete CUDA allocation trace or device-wide peak measurement. It should be supplementary to the already implemented `GGML_CUDA_PATH_STATS` diagnostics and synchronized CUDA/NVML phase samples.
- Updated the P4 temporary ledger and roadmap. The 512 MiB reserve and admission policy remain unchanged; P4 is still blocked on approved live validation and reserve-compliant measurements.


## 2026-12-12 — P4 calibration handover and documentation reconciliation

- Reconciled the Priority 4 sections in `DEVELOPMENT_STATUS.md` and `ROADMAP.md` against the completed source work, user-reported test results, and the historical hardware audit. Both now agree that source implementation and the hardware investigation are complete, but calibrated image admission remains blocked.
- Current image-admission implementation includes payload-free image count/byte/MIME/dimension/pixel metadata, fail-closed profile checks, copied-budget headroom, worker SLEEP/WAKE profile retention, and strict profile identity for model/projector/server/helper fingerprints, runtime settings, logical device, physical NVML GPU identity, and NVIDIA driver version.
- Validation reported by the user: full suites after pixel-aware admission passed **1,082 Python + 104 JavaScript**. Later focused physical-GPU/profile tests passed **7/7**; after adding strict NVIDIA driver identity, the latest focused run passed **8/8**. The full suites have not been rerun after the final driver-identity commits.
- Hardware findings remain unchanged: the CUDA/NVML offset for this GTX 1050 / WSL setup was reconciled to MTMD projector tensor allocations; controlled 20/33 text inference retained 595.95 MiB CUDA free, while image inference reached 427.95 MiB free and breached the 512 MiB reserve by 84.05 MiB. The image breach was reproduced. Do not repeat completed hardware measurements.
- Driver version is a strict profile identity input. Exact llama-server SHA-256 is authoritative build-artifact evidence; the next implementation task is a calibration-evidence record covering executable path/hash/stat, build output, llama.cpp commit, CUDA/runtime/library identity, architecture targets, compiler/toolchain, and effective CUDA compile definitions. The current runtime resolver remains stat-based and must not hash multi-gigabyte artifacts per request.
- User deferred this next implementation step until tomorrow. No calibration record has been implemented, no image profile is enabled, and no reserve/admission/config/build/model change was made.
- Source implementation HEAD before doc-only reconciliation: `aa25c4c720b256ae0fe749ad54e4219dbdc4a40f`. Base documentation reconciliation commit: `cde2de84b2978ccc989a8ec2f8246842890c69be`; subsequent commits only pin the handover revision in the ledger/log. The P4 temporary ledger remains the detailed historical investigation record; it will be retired only after P4 closeout.


## 2026-12-13 — Implement calibration evidence capture and verification

- Added `vramd/core/calibration.py`, an explicit evidence-capture/verification layer outside inference and admission. It records the resolved llama-server path, size, `mtime_ns`, SHA-256 and executable `--version` output. File identity is checked before/after hashing and version capture.
- Model/projector hashes are recomputed during explicit capture/verification and compared with persisted registration inspection records, closing the same-size/same-mtime blind spot for the calibration operation without adding per-request hashing.
- Captured llama.cpp source commit, tracked dirty diff digest, untracked source paths and content digest, and submodule status.
- Added a required build manifest binding build directory, CMake generator/type, CMakeCache path/SHA-256, CUDA toolkit/runtime, linked CUDA library identities where available, CUDA architectures, compiler/toolchain, and explicit `GGML_CUDA_NO_VMM` / `GGML_CUDA_NO_POOL_VMM` values. Optional `compile_commands.json` identity is captured. Supplied linked-library file paths and hashes are checked.
- Included optional fit-parameter helper identity, physical NVML GPU UUID/PCI/name/VRAM, strict NVIDIA driver version, effective runtime settings, and exact GPU-layer target. Optional proposed profile envelope JSON is recorded and reverified as a candidate only.
- Added `vramd calibration capture` and `vramd calibration verify`. Verification requires explicit source/build-manifest paths, so it does not trust paths stored only inside the evidence record. Capture runs only the configured `llama-server --version` query, hashes the specified files, and reads the already-supported NVML physical identity; it does not load a model, run inference, or build llama.cpp.
- Added **14 focused tests** for artifact identity, same-size/same-mtime replacement, runtime/GPU/server drift, evidence checksum tampering, profile candidate changes, CMakeCache and linked-library digest mismatch, dirty/untracked source content, executable replacement during version capture, atomic JSON persistence, and CLI argument parsing. These tests have **not yet been run**.
- Added `docs/CALIBRATION_EVIDENCE.md` and updated Development Status, Roadmap, and the P4 audit handover.
- The evidence checksum is an integrity checksum/stable identifier, not a digital signature. Runtime profile resolution remains stat-based and no evidence record is automatically consumed by admission.
- No local build, llama-server version query, GPU/NVML query, model load, inference, Commander call, reserve/admission/config/model/build change, or profile activation was performed in this implementation session. Hardware audit remains complete and unchanged; image-profile calibration remains pending.


## 2026-12-13 — Calibration evidence captured and verified

- The user ran the focused calibration evidence and CLI tests: **14 passed in 0.86s**.
- Inspected the existing llama.cpp `build-cuda` build and saved a truthful build manifest. No rebuild was performed. The manifest records Ninja/Release, CUDA 12.6, SM 6.1, GCC 13.4.0, `GGML_CUDA_NO_VMM=OFF`, `GGML_CUDA_NO_POOL_VMM=ON`, the CMakeCache digest, and linked CUDA library identities/hashes.
- The configured `llama-server` resolves to the inspected executable; SHA-256: `ecf81d8ab8d05851cc7775c931b17ddd1936552721d8baf0d6bdf54e9f90d9d4`.
- User-approved capture succeeded for `Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M` at 20 GPU layers. Evidence SHA-256: `c69c8ed587efc1383f5fc8301e8e173947f41220048e75d8402d868ea00005e0`.
- The subsequent verification returned `verified: true`, with the same evidence checksum, executable hash, GPU UUID `GPU-46d17b4f-6c07-73d1-19f4-acf151a89737`, and 20-layer target. The manager started/stopped normally; no model was loaded and no inference was run.
- This closes the evidence-capture/verification stage only. The historical 20/33-layer image run still breached the 512 MiB CUDA reserve (427.95 MiB free). The profile registry remains empty and image-bearing admission remains fail-closed pending bounded image calibration in an explicitly approved idle-GPU window.
- No reserve, admission policy, local config, model, projector, llama.cpp build, or profile state was changed.


## 2026-12-13 — Full Python regression after calibration evidence

- User ran `.venv/bin/python -m pytest -q` on the betterVRAMd working checkout.
- Result: **1,099 passed in 138.32s (2:18)**, zero failures.
- This is a full Python-suite result. No new JavaScript-suite run or GPU/image workload is implied by it.
- This supersedes the earlier 1,082-test Python-suite checkpoint for the current validation record. The focused calibration evidence/CLI run remains 14/14 passed.


## 2026-12-13 — Calibration source-provenance race hardening

- Static review found that source provenance hashed the tracked diff and untracked files but did not recheck the Git state after hashing. A source edit during that interval could therefore produce an evidence record assembled from different moments.
- Updated capture to compare commit, working-tree status, tracked diff, untracked path list and submodule status before and after hashing, and to rehash untracked file content. Capture now fails closed if those snapshots differ.
- Strengthened file identity race detection by comparing device, inode, size, modification time and change time before/after hashing.
- Added a regression test that mutates a tracked source file during capture and expects a clear failure.
- Updated the calibration evidence documentation and development status. The new test has **not yet been executed**; existing user-reported validation remains 1,099 Python tests and 14 focused calibration tests before this addition.
- No model load, inference, GPU query, build, Commander action, configuration change, reserve change or profile activation was performed.


## 2026-12-13 — P4 calibration matrix inspected; retained-worker follow-up and implementation-only phase

- Inspected the complete archive from session `20261213-132932`. Archive SHA-256: `a4247e368d2b11a148792f679985c51e506e9a42af1f4b3893edea584bf7c25d`; candidate evidence SHA-256: `9cba7022cc750eb8a867154e14a429557605b0b8c59edf3cc7b8ff7d46de24ad`.
- Aggregated all 15 run records (five cases × three repetitions): every record completed with no request/cleanup error; 543 CUDA samples; global minimum 647,967,540 bytes / 617.95 MiB free; zero samples below the 512 MiB reserve. This passes the measured workload-envelope criterion for the exact 16-GPU-layer / 6,144-context JPEG/PNG candidate.
- Candidate envelope: static JPEG/PNG, max 4 images, 1,228,800 pixels per image, 4,915,200 aggregate pixels, 4,053,930 aggregate encoded bytes. The proposed 1 MiB headroom is a placeholder, not a production recommendation. WebP remains excluded for the tested build due to decoder rejection before image processing.
- The matrix used one request per process and does not prove manager-owned repeated SLEEP/WAKE on a retained worker. Ordinary shell `run --image` was correctly rejected because the production profile registry remains empty. A `calibration run` attempt failed evidence verification before image inference: manager-global context was 2,048 while the retained worker was launched with `--context 6144`. Source review also found that current calibration setup can unload an already-retained worker. No managed image inference occurred in this attempt.
- The P4 follow-up is now explicitly source-only: make the one-use calibration capability reuse the existing retained worker without unloading it; compare evidence with effective worker launch identity/settings; preserve scheduler and typed CUDA/NVML diagnostics; revoke the capability and return the same worker to sleep. Do not rerun the matrix. Any later hardware probe requires explicit user approval and a suitable idle-GPU window.
- Implemented and user-validated the CLI `model sleep` command, including retained-worker behavior. Focused `tests/test_cli_model_sleep.py tests/test_cli_model_unload.py` passed **5/5**. The command finds the currently running worker state, sleeps the awake model, and retains its worker/registration.
- Fixed CLI configuration manager routing: session `config set` uses the existing shell manager; persistent `--persist` edits do not start a manager. The routing decision is shared by standalone CLI and shell dispatch. The earlier command incorrectly started/stopped a separate manager inside the shell and left the shell's manager unchanged. Manager safeguards continue to reject worker-launch setting changes while a worker is retained. Routing regression tests were authored but have not been executed.
- Reconciled the P4 status, roadmap, calibration runbook/evidence, configuration reference, documentation index, and README. Promoted the calibration results from a temporary note to `P4_CALIBRATION_RESULTS.md`; refreshed the detailed P4 audit handover while preserving its chronological investigation history.
- Latest full Python result remains **1,099 passed in 138.32s**; focused calibration evidence tests passed **14/14** before one additional source-provenance race test was added. The new provenance and CLI routing tests remain unrun. Latest full JavaScript checkpoint remains **104/104**.
- The user cannot run further model-load/inference/GPU tests for the time being. Current phase is implementation-only: no tests, builds, model loads, inference, GPU queries, benchmarks, or Commander actions. Add/review source and tests, but clearly mark tests unrun.
- betterVRAMd branch: `vmm-sleep-wake`; source HEAD at the start of this reconciliation: `a6275dd560aab36724625c663dc302620bccf9aa`. Documentation updates were committed afterward on the same branch. No local test/build/hardware operation was performed during this documentation reconciliation.


## 2026-12-13 — File-bearing inference lifecycle progress implemented (software validation pending)

- Added request-scoped progress callback ownership to the manager's queued submission path. The callback is registered before the request can be claimed, removed on queued cancellation, and released when execution reaches a terminal state.
- The API forwards queued request progress through SSE as typed `bettervramd.request` progress events. The SSE consumer validates/parses these events, and the WebUI updates the active message/composer status without fabricating token deltas.
- Manager progress stages now include image-input validation, preparation/wake, image processing plus generation, cleanup, and successful return to sleep. Existing text streaming remains unchanged.
- CLI interactive chat now uses `LifecycleReporter` and passes `on_progress`, matching the existing CLI `run` path. It finishes the lifecycle indicator when reasoning/content streaming begins or when the request terminates.
- Authored focused tests for manager callback registration/cleanup, API image-request progress, SSE event parsing, WebUI status handling, and CLI chat callback wiring. **None of these tests have been executed.**
- This is source implementation only. No local tests, builds, model loads, inference, GPU queries, or Commander actions were performed.
- The next P1 items are Manage → Advanced focus/caret retention during background refresh and registered-metadata cache hit/miss/invalidation diagnostics. P4 retained-worker calibration remains a separate source-only task.
- betterVRAMd branch: `vmm-sleep-wake`; source changes for this slice are committed on the branch. Software validation remains pending by user preference.


## 2026-12-13 — P1 Settings focus and metadata cache diagnostics implemented

- Manage → Advanced now renders its specialist editors once after the first successful inventory load. A transient schema fetch failure during background refresh no longer forces a rebuild of existing editors, preventing focused controls from losing their DOM focus, caret and unsaved value. A focused source regression was authored; browser acceptance and tests remain pending.
- Model/projector inspection now exposes per-file actions: unchanged stat fingerprint cache hit, changed fingerprint with matching SHA-256 and metadata reuse, or metadata reinspection after content identity change. Startup logs summarize the action at INFO and identify each file/action at DEBUG.
- Added deterministic temporary-file regression coverage for fingerprint cache hits, hash-verified metadata reuse, and actual content-change reinspection. The test is authored but has not been run.
- These are source-only changes. No tests, builds, model loads, inference, GPU queries or Commander actions were performed.
- Remaining P1 acceptance: execute focused software tests when the user asks to resume validation, then verify Advanced focus/caret retention in the browser. The cache behavior requires only temporary-file tests, not a real model load.


## 2026-12-13 — Retained-worker multimodal calibration path implemented (unvalidated)

- Changed calibration sessions to bind to a specific model and retained worker PID. Session acquisition now requires a healthy, sleeping worker, checks the candidate's exact GPU-layer placement, and validates the candidate against the worker's effective configuration.
- Added a retained-worker snapshot API exposing effective config, PID, GPU-layer placement/policy and lifecycle state. Calibration evidence verification now uses the worker config, fixing the 2,048 manager-default versus 6,144 per-load context mismatch without changing the manager's global configuration.
- Changed lifecycle preparation to reuse the existing retained worker for the one-use calibration request. It no longer unloads/replaces the worker or requires a pre-existing production admission record for the private capability; candidate identity and exact placement are revalidated at lifecycle boundaries.
- Manager calibration reservation blocks ordinary submissions and concurrent model lifecycle operations, authorizes exactly one image request for the bound model, and verifies the same worker PID on release.
- Successful calibration cleanup returns the same retained worker to SLEEP 2.0 without retention-limit eviction. Wake, request, or sleep uncertainty quarantines and preserves the worker rather than using calibration cleanup to unload it.
- Calibration run records now include worker PID before/after, final state, same-process identity, and sleep-restoration status. A run is complete only if the same process is confirmed sleeping.
- Authored mock/unit/CLI coverage for retained-worker reuse, worker-effective context, exact GPU-layer placement, session/model/PID binding, lifecycle isolation, sleep restoration, and non-destructive failure/quarantine. **No tests have been executed.**
- The earlier shell attempt remains a failed pre-inference attempt; no managed image inference has yet been performed. The completed 15-run one-process calibration matrix is unchanged and must not be repeated.
- No local tests, builds, model loads, inference, GPU queries or Commander actions were performed. The implementation is source-only and not yet software-validated.
- Source code baseline for this slice began at `90dccb24cdf6b355ef1a06549377a3aac8550d6c`; subsequent source/test commits remain on `vmm-sleep-wake`.



## 2026-12-14 — Retained-worker startup cleanup fix and full software validation

- Corrected pooled-worker status reporting so healthy retained sleeping workers are distinct from workers requiring cleanup. The API exposes `worker_cleanup_required`; the WebUI uses it for the cleanup warning, lifecycle label, recovery button, and worker drawer state. A retained sleeping worker is no longer treated as a failed or orphaned worker merely because no model is currently awake.
- User restarted the application with two Auto-Init models and confirmed startup is clean: both models initialized, each worker entered SLEEP 2.0 and remained retained asleep, and neither the false **Cleanup required** warning nor **Recover retained Worker** button appeared.
- Updated the stale static-WebUI regression assertion to expect the cleanup-required state rather than the old retained-worker predicate (commit `4dab5b8`).
- User-run full validation after pulling the test correction: `.venv/bin/python -m pytest -q` **1,249 passed in 146.07s**; `node --test tests/*.js` **124/124 passed**; `node --check vramd/web/app.js` passed.
- This closes the software-regression checkpoint and the Auto-Init false-recovery startup issue. It does not close P4 managed multimodal calibration/hardware acceptance, which remains a separate bounded activity requiring a stable GPU/WSL environment and explicit user authorization. Do not repeat the completed 15-run calibration matrix.
- Next practical acceptance item: when convenient, browser-check Manage → Advanced focus/caret/value retention across a background refresh. The source regression is already covered by the green JavaScript suite. Keep P4 hardware work deferred until the GPU environment is stable; no broad test rerun is needed absent a concrete change.


## 2026-12-14 — Reconcile and retire implementation closeout audit

- Reconciled the durable findings from `IMPLEMENTATION_CLOSEOUT_AUDIT_TEMP.md` into `DEVELOPMENT_STATUS.md` and `ROADMAP.md`; the temporary audit is now retired.
- Priority 1 is closed. The user confirmed Manage → Advanced focus retention in the browser. The earlier startup/workspace delay is also closed and user-accepted. The permanent status now records the image-context, Edit/Regenerate/Branch and restart-safe Regenerate, History bulk-delete, Current-only delete-all, Thinking-preference, Auto-Init, and retained-worker cleanup-state acceptance outcomes.
- Auto-Init browser/startup acceptance: two selected models initialized sequentially, each entered SLEEP 2.0, and both workers remained retained asleep. The user confirmed no false **Cleanup required** warning and no **Recover retained Worker** button.
- The user confirmed the latest complete software baseline: `.venv/bin/python -m pytest -q` **1,249 passed in 146.07s**; `node --test tests/*.js` **124/124 passed**; `node --check vramd/web/app.js` passed.
- P4 as a whole is explicitly deferred by the user for another day. No explicit Calibrate browser check, managed retained-worker probe, diagnostic review, or hardware work is scheduled until the user reauthorizes P4 and a suitable stable GPU/WSL window is available. Preserve the completed 15-run matrix; do not repeat it.
- P6 remains design-only: no executable plugin or external connection is authorized before product/security design. P7 Library/PDF browser acceptance remains deferred by user choice. These boundaries remain in the permanent roadmap.
- No production code changed in this documentation closeout.
