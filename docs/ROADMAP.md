# Roadmap

This is the active implementation and acceptance plan. Use `DEVELOPMENT_STATUS.md` for current implementation facts and evidence, `DEVELOPMENT_LOG.md` for dated changes, and `FUTURE_IDEAS.md` for speculative or not-yet-approved work.

Archived `docs/legacy/` material is historical only and is not an implementation specification.

## Architecture and scope

- Model registration is separate from loading model weights. Registered models remain unloaded until explicitly selected for inference.
- betterVRAMd owns scheduling, admission, worker supervision, and lifecycle policy. The custom llama.cpp worker owns model/context and backend operations used to implement SLEEP 2.0 / WAKE.
- The current worker contract permits one awake model at a time, with a configurable pool of retained sleeping workers. Multiple simultaneously awake inference models are not a missing requirement for this scope.
- Worker control uses private inherited-descriptor AF_UNIX IPC; cancellation uses an independent request-ID control channel.
- Model-weight VMM and ordinary CUDA temporary allocations are separate concerns. MMProj/MTMD is reconstructed from its configured file on WAKE and is not preserved by model-weight VMM.
- Do not use llama.cpp's built-in `/internal/sleep` as betterVRAMd's lifecycle policy.
- Plugin catalog entries are declarative metadata only. No plugin installation, external connection, executable plugin, or model-initiated tool invocation is currently authorized.

## Current implementation baseline

**Latest automated regression baseline (user-run 2026-12-11):** full Python suite **1,030 passed in 132.56s**; complete Node suite **96/96 passed, 0 skipped or cancelled**. Python compileall, root and command-group CLI help, configuration validation, read-only model/resource/queue/cache JSON checks, and full interactive CLI/TTY acceptance also passed. These automated results are distinct from live hardware acceptance.

**Live hardware:** the Qwen3.5 4B + matching BF16 mmproj worker loaded at automatic placement (22/33 GPU layers), completed multimodal inference after manager-controlled SLEEP/WAKE and MTMD reconstruction, and unloaded cleanly. However, llama.cpp's device-wide phase telemetry reached **3683.92 MiB used / 411.95 MiB free**, crossing the configured 512 MiB runtime reserve by **100.05 MiB**. The external one-second sampler reported a much lower peak; the discrepancy remains unresolved. Two exact-text requests returned `.` instead of `OK`. Therefore P4 live measured admission is **not accepted** and text-response correctness failed in that run.

**CUDA allocator separation:** P5 is **PASS at compiled source-path and representative runtime level**. The compiled backend uses `GGML_CUDA_NO_POOL_VMM=ON` while model-weight VMM remains enabled; source-path inspection confirms ordinary temporary allocations route through `ggml_cuda_pool_leg`. The same linked server performed representative inference and model-weight SLEEP/WAKE, and the three targeted VMM CTests passed 3/3. No per-allocation runtime trace was available.

The WebUI redesign and follow-up design/interaction work are complete and user-accepted. The user now explicitly confirms that both the CLI and WebUI are visually clean, consistent, and appealing. Their visual presentation is closed, not an open priority. The latest user-run automated regression is 1,030 Python / 96 Node tests (2026-12-11), and interactive CLI/TTY acceptance is PASS. Earlier pre-redesign failures are historical, not open redesign defects. Dedicated Library/PDF browser acceptance remains deferred by user choice; backend/API capability gaps remain deferred rather than represented as working UI actions. See [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) for the consolidated design and evidence.

Implemented source includes the persistent model registry, default-model selection, per-model workers, retained sleeping workers, manager-controlled SLEEP/WAKE, unload/reload recovery, resource admission with an opt-in GPU budget overcommit policy, queueing and cancellation, text SSE, capability-aware Thinking, multimodal image input, persistent conversations, managed image attachments, the local Library, explicit TXT/Markdown/PDF text Library attachments, persistent configuration overrides, schema-driven Settings, CLI configuration/per-load overrides, ASCII-oriented CLI output, and a permissioned but non-executable Tools/Plugins catalog.

Live Qwen3.5 + matching BF16 mmproj acceptance has demonstrated text and image inference after fresh load and repeated SLEEP/WAKE, Thinking separation, streaming, request cancellation, conversation restoration, and explicit unload. This does not imply every dashboard control or every failure path has live browser/hardware acceptance.

## Priority 0 — Chat completion safety and conversation recovery

**Status: COMPLETE (2026-12-11).** The chat completion-safety and conversation-recovery implementation is complete, the terminal-outcome and template-capability regression coverage is in place, and the user has confirmed real inference testing has already been performed. Real model behaviour is template-dependent; this priority does not require every model to produce identical reasoning or final-answer behaviour.

The implementation preserves the distinction between prompt/context overflow, generation ending without a final answer, cancellation/interruption, and genuine worker/runtime failure. Incomplete outcomes remain visible and recoverable, while unanswered exchanges are excluded from subsequent model context. Useful partial output remains available. Persistent /turns reconstruction, request history, browser restoration, retry, and streaming paths follow the same recovery rules.

Acceptance evidence:

1. The full Python regression suite passed **1,030 tests in 132.56s** and the complete Node suite passed **96/96 tests** on 2026-12-11.
2. The real manager is exercised with deterministic template-capability profiles covering reasoning plus budget support, reasoning without budget support, and no reasoning channel. The manager forwards the budget only when the mock backend advertises support and uses a final-only fallback when reasoning is unavailable.
3. A reasoning-only mock completion with finish_reason="length" is persisted by the real conversation API as an incomplete assistant turn, retaining reasoning and no misleading empty final answer.
4. Existing regression coverage exercises empty and whitespace-only answers, partial failed/cancelled output, interruption restoration, context-overflow errors, context trimming, attachment preservation/exclusion, retry/follow-up, and persistent conversation rebuilding.
5. The user confirms that real inference has already been tested. Its behaviour is model/template-dependent; no additional live inference or GPU test is required to close this priority.

The Mock Runtime verifies manager/API orchestration and safe capability handling. It does not claim to emulate llama.cpp's actual token sampler or prove every model template. The custom fork's capability reporting and request propagation remain the source of truth for whether a particular model can use the reasoning budget.

Detailed design, defaults, fork-specific notes, and validation boundaries are maintained in [CHAT_REASONING_BUDGET.md](CHAT_REASONING_BUDGET.md).

P0 is closed. Do not reopen it without a reproducible regression or a newly identified model/template defect. Live measured-memory admission remains a separate P4 issue.

## Priority 1 — WebUI redesign and follow-up closeout

**Status: COMPLETE.** The WebUI redesign and the subsequent follow-up design/interaction work are implemented and accepted by the user. The user explicitly confirms that the CLI and WebUI are visually clean and appealing. The latest user-run full regression on 2026-12-11 passed **1,030 Python tests** and **96 Node tests**.

The accepted scope includes queue-backed chat, independent per-conversation drafts and request activity, Continue/Retry behavior, Current/Recent sidebar semantics, History side preview, conversation rename/header identity, persisted message metadata, composer generation progress, Settings and Registry feedback/layout refinements, compact dialogs, model-specific projector selection and matching, top-bar worker/queue status, closeable Inspect/Resource Preflight panels, and resident-versus-awake model actions. The consolidated implementation and acceptance record is in [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md).

Do not reopen accepted UI behavior or carry forward stale temporary checklist items as outstanding work. A concrete regression is required before revisiting these items.

**New focused WebUI regression reported (2026-12-11):** In Models → Manage → Advanced, text inputs lose focus when the page's automatic refresh runs. This interrupts typing and can make longer values difficult to enter. Track this as a concrete interaction regression, not a reopening of the accepted visual redesign. Fix the refresh/update path so background refreshes do not replace or re-render the focused input, reset its caret/selection, or discard its in-progress value. Acceptance: keep an Advanced text field focused while at least one automatic refresh occurs; typing continues uninterrupted, caret position remains stable, and the entered value is preserved. Also verify the normal refresh still updates model/runtime information.

**Focused WebUI startup performance issue (2026-12-11): IMPLEMENTED AND USER-VALIDATED.** The investigation identified expensive registered-model/projector metadata inspection and model-directory discovery in the initial API refresh path. Those operations ran while holding the manager operation lock, so model-list and discovery requests could delay otherwise unrelated status/resource/config requests. The work has been moved into backend startup, before the HTTP API is exposed. Startup emits normal INFO-level progress for runtime services, registry inspection, model discovery, projector checks, and readiness. Prepared results are cached and reused by ordinary model-list/discovery API calls; discovery does not auto-register files. Explicit inspection and alternate-directory scans remain available. The focused projector-persistence/startup-preparation suite passed **3 tests in 0.48s** (user-run). A real cold start prepared 4 registered models and 3 discovered candidates, then exposed the API after reporting readiness. The user confirmed that the previous WebUI workspace delays no longer occur. The intentional startup preparation cost is now visible and is not repeated on ordinary WebUI navigation/refresh.

**Persistent registered-model metadata: IMPLEMENTED; FOCUSED TESTS AND STARTUP CACHE REUSE USER-VALIDATED (2026-12-12).** Registration strictly inspects the main GGUF and any associated projector before saving; failed inspection rejects registration. The registry manifest persists full inspected metadata, per-file SHA-256, and independent resolved-path/size/mtime fingerprints for model and projector. Ordinary startup reuses unchanged records without hashing or parsing large files. A changed fingerprint triggers SHA-256: matching content refreshes the lightweight fingerprint, while changed content is re-inspected and persisted. Legacy registrations without inspection records are upgraded on startup. Projector reassociation reuses verified model metadata and inspects the new projector. Forced verification/reinspection is exposed through `manager.inspect_model(name, force=True)` and `GET /v1/models/{name}/inspect?force=true`. Cached structural compatibility remains distinct from runtime compatibility; discovered-but-unregistered candidates remain separate. The user-run focused regression suite passed **115 tests**. A first startup migrated 4 legacy registrations in approximately 5m16s; subsequent startups with the same 4 registrations and then 5 registrations completed in approximately 1 second, and the user confirmed that the WebUI opens without delay. Remaining follow-ups are explicit cache-hit/miss/invalidation log wording and a deliberate live file-change/reinspection test.

The following are separate capability boundaries or deferred acceptance choices, not unfinished redesign work:

1. **Conversation archive:** unavailable because the conversation API has no archive operation.
2. **Chat system instructions, separate context overrides, and custom response formatting:** unavailable because the current Chat API does not expose them.
3. **Executable Tools / Plugins, external discovery/installation/connections, and model-initiated tool calls:** future work pending separate product design, security review, and Priority 6. The current catalog remains metadata and dormant permission state only.
4. **Library search/indexing/retrieval:** deferred until search scope and API behavior are designed. Automatic prompt injection remains out of scope.
5. **Application Restart:** disabled until a supported supervisor/restart operation exists. Exit remains an orderly shutdown.
6. **Terminal streaming and safe log reading:** unavailable until bounded API endpoints exist; do not expose shell or arbitrary filesystem access.
7. **Library/PDF browser acceptance:** remains deferred by the user's explicit earlier decision. Do not schedule it without renewed authorization.
8. **Real-runtime concurrency and hardware stress:** keep separate from visual WebUI acceptance. The user clarified that the observed two-model-loaded limitation on their computer is a host/computer-side issue, not a betterVRAMd application defect. Do not track it as an application bug or infer that all hardware stress scenarios have passed.

## Priority 2 — Monitoring and operational visibility

**Status: COMPLETE (2026-12-11).** Runtime overview, per-worker lifecycle diagnostics, request details, live RAM/VRAM transitions, refresh behavior, API availability feedback, and startup connection status have all been accepted in the browser.

1. Preserve selected request/queue diagnostic details while background polling refreshes the Monitoring workspace; avoid resetting expanded/selected request context when the underlying list is refreshed. **Implemented and browser-accepted (2026-12-11).** Expanded request details remain present and readable across refreshed request entries, including repeated entries for the same conversation turn.
2. Make request lifecycle transitions, worker/model state, and resource snapshots understandable without duplicating the global status bar. The Monitoring runtime overview surfaces manager state, active/default model, retained/awake/sleeping/quarantined worker counts, the configured sleeping-worker retention limit, per-worker state/process diagnostics, and lifecycle errors separately from memory meters and request history. **Browser-accepted (2026-12-11): PASS.** The user checked the runtime summary across startup, awake, sleeping, multiple retained workers, and fully unloaded states. Active model, default model, and worker counts/states remained consistent.
3. Ensure empty, stale, unavailable, and failed telemetry states are distinguishable and recoverable. Independent endpoint refresh, stale-endpoint reporting, and manual refresh are implemented. RAM/VRAM cards distinguish live, stale last-known readings, and unavailable/incomplete telemetry without treating missing measurements as zero. **Browser-accepted (2026-12-11): PASS.** The user confirmed telemetry updates at startup, load, SLEEP (VRAM to RAM), WAKE (RAM to VRAM), and unload. Stopping the local API leaves the last readings visible and prevents a misleading refresh; after restarting the API, a browser reload restores the connection. The user accepted this behavior for the local application workflow, where the browser tab is not expected to remain in use after intentional application shutdown. CPU utilization remains unavailable by design because the API does not expose it.
4. Keep operational diagnostics separate from persistent conversation history. The Monitoring refresh control announces manual refresh activity, disables duplicate refreshes, and exposes workspace busy state to assistive technology; background polling avoids repeatedly announcing successful refreshes and only announces recovery after an error. Request details expose the effective Thinking budget, backend finish reason, prompt/generated-token usage, incomplete outcomes, input, generation options, reasoning trace, output, and actionable error text. **Browser acceptance (2026-12-11): PASS.** Completed mock requests and a failed projector/model compatibility preflight displayed readable, useful details. The focused dashboard feedback suite passed **60/60** and the targeted JavaScript suite passed **37/37**.
5. The global API connection indicator now checks the lightweight `/health` endpoint independently at startup rather than waiting for the full Monitoring refresh. **Browser-accepted (2026-12-11): PASS:** the user confirmed the indicator turns green promptly. The missing `/assets/model-selection.js` static dispatch entry was also corrected; the user confirmed both related Chrome console errors are gone after pulling and refreshing. Regression coverage was added for health-first connection status and asset serving.

The Monitoring acceptance is closed. No further Monitoring work is scheduled without a reproducible regression. The latest focused changes are recorded in commits `4f761d6`, `2390ea2`, and `aca117a`.

## Priority 3 — CLI parity and terminal acceptance

The CLI has a substantial ASCII/JSON/quiet output foundation, shell history/completion, configuration editing, per-load GPU/context/parallel-slot/thread overrides, estimate-only load/resource paths, and explicit unload-all behavior. The full Python/Node automated baseline passed, and the interactive TTY acceptance is now **PASS**: command dispatch, help, Tab completion, Up-arrow history, history directory/file permissions, command-specific help, Ctrl-C recovery, and piped/non-TTY output were exercised. Session 31 also exercised explicit model load/unload and inference in the persistent shell. No separate CLI acceptance session remains open.

1. Audit command help, argument names, defaults, and error guidance across model, resource, queue, config, cache, run, and chat commands. The interactive shell's Tab completion now includes its built-in help, exit, and quit commands as well as argparse commands/options; Queue history/cancellation descriptions are aligned with lifecycle behavior; human-readable queue history uses a compact operational summary with the actionable `req_id` field matching `queue cancel`, while JSON retains the full `request_id` metadata. Shared GPU policy validation is used by model load and resource estimate. Model load resolves unique case-insensitive registered-name prefixes (including exact names) consistently in interactive, JSON, and non-interactive use; ambiguous prefixes offer a numbered interactive choice and remain prompt-free errors in JSON/non-interactive use; focused regression coverage now explicitly checks the non-TTY no-prompt path. Run now documents the required positional prompt with copyable quoted examples. Both `run --predict` and `chat --predict` reject zero and negative token limits at argument parsing, `queue cancel` rejects non-positive request identifiers, and model-load/resource-estimate context, parallel-slot and thread overrides are range-checked before manager startup; positive-limit parser regression coverage is part of the current CLI test suite; model load and resource estimate include common option examples, and run/chat model defaults are described as active model followed by default model. Help-output regression coverage is included in the current Python suite; the latest full run passed 1,030 tests. Model registration help now labels the GGUF path, explains that registration does not load weights, and documents the optional projector plus the subsequent load step; resource estimates label their model argument, and queue cancellation identifies the request ID source. New help assertions cover these explanations and normalize wrapped terminal output before matching phrases. Model info, inspect, default, unload, and unregister now identify their MODEL argument and explain the active-model/all-resources distinction for unload. New parser-tree coverage checks that every leaf command exposes the same --debug/--no-debug/--no-color/--quiet switches, and verifies the model-load estimate and required run-prompt help text. Existing `model load --estimate` coverage verifies that GPU/context/parallel-slot/thread overrides reach the estimator; new cases additionally verify that omitted model names resolve through the configured default and that invalid `--force --estimate` is rejected before model lookup, estimate, or load/wake.
2. Confirm default-model chat works without `-m`; explicit load/unload and `model unload all` retain their documented semantics. The CLI continues to pass an omitted model through to the manager, which resolves active model first and persisted default second; focused regression coverage now checks that contract and the chat help documents `/file` and `/image`.
3. Ensure JSON output is stable and contains no progress/banner text; quiet mode preserves answers, results, JSON, and errors. Set-valued fields are serialized in deterministic sorted order, and strict JSON now rejects NaN/Infinity rather than emitting non-standard numeric tokens. Model-load JSON mode suppresses console lifecycle logs and lifecycle progress so stdout contains only the JSON result.
4. Ensure redirected/non-TTY output has no terminal control sequences and preserves complete values; interactive TTY progress remains concise. Redirected table and lifecycle output have regression coverage that checks actual carriage-return and ANSI escape characters; the management shell and interactive chat now omit banners, prompts, and chat-only notices when stdin is not a TTY so piped output stays clean.
5. Complete shell completion/history/permissions, cancellation exit-code, and piping/redirection acceptance. Readline completion now includes root shell built-ins and filesystem paths for `model register PATH`, `model register ... --mmproj PATH`, and the optional GGUF path accepted by `model load`, including when load options precede the path; tilde-prefixed home paths are preserved in returned candidates. File suggestions are restricted to `.gguf` entries while directories remain navigable. Focused regression coverage checks path filtering and avoids suggesting a second positional model path. Non-TTY shell/chat decoration suppression and redirected-output/strict-JSON regression coverage are included in the current Python suite; the latest full run passed 1,030 tests. Queue help now accurately describes all request states and cooperative running-request cancellation. Interactive-shell syntax errors, unknown/incomplete commands, disallowed commands, argparse failures, and non-zero command results now go to stderr; recoverable command failures remain inside the shell but set its eventual process exit status to non-zero. Cancellation status 130 is preserved when a command is interrupted or Ctrl-C is pressed at the shell prompt, including when application shutdown subsequently reports an error; Ctrl-C at the chat prompt now also returns 130, while EOF remains a normal exit. Shell history now opens existing files without following symlinks, verifies the opened object is a regular file, restricts it to mode 0600, and saves through a private temporary file plus atomic replacement; regression coverage includes pre-existing and swapped symlinks. The unique case-insensitive prefix resolver now passes the canonical registered name to the manager. Focused regression coverage is included in the latest full Python regression baseline (**1,030 passed**).

6. Interactive CLI chat now accepts `/file PATH` for local TXT, Markdown and text-based PDF documents, alongside `/image PATH`. Attachments are included in the next user turn and retained in chat history; `/clear` removes pending attachments and history. The same four-document / 128 KiB combined extracted-text budget applies across the conversation, with a 10 MiB source-file cap and the existing 100-page PDF/no-OCR behavior. Focused regression coverage is included in the latest full Python regression baseline (**1,030 passed**).

Acceptance: **PASS for the current CLI/TTY and visual presentation scope.** The user explicitly confirms that CLI output and interaction now look clean and appealing. Future CLI changes should retain the same automated and terminal regression coverage.

## Priority 4 — Multimodal resource accounting and recovery

**Lifecycle and deterministic recovery are demonstrated; conservative live measured admission remains BLOCKED.** An optional `[worker].sleep_before_unload` safeguard has been implemented (default off) and **hardware-accepted by the user on 2026-12-11**. With the setting enabled, both the Models → Manage Unload action and the top-bar Unload action completed the SLEEP → STOP sequence. API logs confirmed SLEEP 2.0 success and the sleeping state before each worker process group was stopped. Both paths were exercised; the PC did not crash or freeze. The focused regression tests added for ordering, skip conditions, failure preservation, shutdown ordering and config propagation still await execution. The estimator/admission regression group passed **19 tests** and Python compileall passed. The estimate-only Qwen3.5 + BF16 mmproj check selected **22/33 GPU layers**, estimating **3302 MiB VRAM** against **3344.75 MiB available**, with the mmproj included in the no-allocation measurement.

The live Qwen3.5 + BF16 mmproj run reached worker-ready state at 22/33 GPU layers. It passed retained-worker SLEEP/WAKE, MTMD release and reconstruction, multimodal inference after WAKE, explicit unload, and cleanup. The same worker remained alive across SLEEP/WAKE. Deterministic MTMD reconstruction-failure/quarantine/cleanup tests passed **121/121** across the focused lifecycle modules; these are test-double paths, not live GPU failure injection.

**Additional live acceptance (user-confirmed 2026-12-11):** the first real photograph-based inference test with the matching BF16 mmproj succeeded. Starting from a sleeping worker, the application woke the model, restored and used the projector, generated a correct description of the *Bolacha Belga* box and cookies, then automatically returned the model to sleep. The user confirms this is the intended lifecycle and that the real mmproj path is now proven. The multimodal answer was displayed only after generation completed; progressive thinking/output streaming is a separate WebUI follow-up. This success does not change the blocked measured-admission status below.

**Measured-admission failure:** llama.cpp device-wide phase telemetry reported 3635.92 MiB used / 459.95 MiB free after initial MTMD initialization, 3633.92 MiB / 461.95 MiB free after WAKE reconstruction, and **3683.92 MiB / 411.95 MiB free** during image inference. The final reading crossed the configured 512 MiB runtime reserve by **100.05 MiB**. The external one-second nvidia-smi sampler reported a lower maximum of 3082 MiB used / 926 MiB free. This telemetry discrepancy remains unresolved; the earlier 3771.92 MiB used / 323.95 MiB-free peak is also unexplained. Two text smoke requests returned `.` instead of exact `OK`, despite scheduler/backend completion.

**Source-audit finding:** the ordinary worker and no-allocation fit helper share llama.cpp defaults of n_batch=2048 and n_ubatch=512. Optional layer-input and next-token device buffers are disabled in the ordinary completion context, and the context output buffer is host-backed rather than ordinary VRAM. The principal active VRAM categories are model-weight VMM mappings, KV/recurrent context state, scheduler compute buffers, and MTMD projector weights/shared compute buffers.

A concrete undercount candidate is the P5 temporary CUDA allocator path: with GGML_CUDA_NO_POOL_VMM enabled, ordinary temporary allocations use ggml_cuda_pool_leg. Fresh allocations request 1.05 times the requested bytes, and freed blocks remain cached for reuse. llama_context memory breakdown reports active scheduler buffer sizes, not this look-ahead or retained pool cache. This is a plausible contributor, **not a proven explanation** for the 100.05 MiB overrun or the larger NVML/CUDA discrepancy.

The matching llama.cpp fork now has two separate opt-in diagnostic layers. The earlier `GGML_CUDA_POOL_STATS=1` counters remain pool-local and their absence in the prior inference run remains unexplained. New source-only path diagnostics are implemented at fork head `8b9a6b72fff7423fefe560546509c08be8a82f83` (branch `bettervramd-vmm): set `GGML_CUDA_PATH_STATS=1` to log each temporary-pool selection and the first occurrence of each central matmul route per logical CUDA device, including tensor types/dimensions and early cuBLAS fallback reason. The diagnostic is disabled by default and does not change pool selection, model-weight VMM, allocator behavior, admission policy, or synchronization. It has **not been built or run**.

A source-only follow-up checked Google's suggested `DEBUG_CUDA_MALLOC` and backend logging route against the current fork head. The macro exposes only limited legacy-pool cache/request details on fresh allocations, not a peak or complete allocation trace; a CUDA-target compile definition is the reliable way to enable its `.cu` guard. `GGML_BACKEND_LOG_LEVEL` is not present in the inspected source set; common llama.cpp verbosity uses `-lv 5` / `LLAMA_ARG_LOG_VERBOSITY=5`. These logs are supplementary and do not replace phase-aligned CUDA/NVML measurements.

Instrumentation history:
- c65489de1b82a4035b04d75f58cbac4c739895e9 adds opt-in `GGML_CUDA_POOL_STATS=1` counters for the legacy CUDA temporary pool.
- eb8aa951d36f92e96a35959eb912ff96b0f4d62e synchronizes active llama contexts before timestamped CUDA/backend phase samples and adds a first-successful-MTMD-encode sample.
- 8b9a6b72fff7423fefe560546509c08be8a82f83 adds opt-in pool-selector and central matmul-route diagnostics.
- CUDA phase readings use `cudaMemGetInfo`; NVML remains sampled independently by betterVRAMd's GPUMonitor, so comparisons must use timestamp-aligned samples and matching device identity.

The Google-provided CUDA/NVML explanation is a useful checklist, but its PyTorch `memory_allocated()`/`memory_reserved()` layers do not directly apply to llama.cpp. Crucially, the previous discrepancy had CUDA reporting approximately **514 MiB less free memory** than the one-second NVML sample. Generic CUDA-context overhead alone does not explain that direction. The discrepancy remains unresolved.

Next approved hardware window: record an idle NVML/device-process baseline; after CUDA context initialization, capture synchronized CUDA and NVML readings; repeat after model/projector load, inference (including MTMD encode), manager sleep, and unload/worker shutdown. Include wall-clock and monotonic timestamps, PCI/device identity, CUDA total/free, NVML device and per-process usage, existing admission estimates, and the existing build cache plus mapped worker-library path/hash. A one-second NVML sampler may miss short peaks, so align phase samples and retain the sampler as supplementary evidence.

Investigation handoff: [P4_VRAM_AUDIT_TEMP.md](P4_VRAM_AUDIT_TEMP.md) records prior source audits, diagnostic attempts, confirmed findings, source locations, and the unchecked investigation ledger. Read it before continuing P4; update it after each investigation so completed work is not repeated. Promote only durable conclusions and acceptance changes into this roadmap/status/log, then delete the temporary ledger when P4 closes.

Next work:
1. The source audit now establishes that `ggml_cuda_pool_leg::log_stats()` emits on fresh allocation, reuse, and free, not only at pool destruction. `GGML_CUDA_POOL_DEBUG=1` selects a separate direct `cudaMalloc`/`cudaFree` debug pool with no pool-stat output. betterVRAMd workers inherit the API process environment, but the prior API/worker value of this flag was not recorded. The recorded `GGML_CUDA_NO_POOL_VMM=ON` build excludes the temporary VMM pool while leaving model-weight VMM separate. On SM 6.1, MMQ-few is unavailable; eligible quantized small-batch operations can select MMVQ and its pooled Q8_1 scratch, but early fallback guards and tensor dimensions/types determine the actual route. The exact route from the prior Qwen run is not recoverable from static source. Do not infer pool non-use from missing logs.
2. The opt-in source diagnostic is implemented but not compiled or run. At the next separately approved local validation, first inspect saved launch evidence and the existing CMake cache/mapped worker library (path and SHA-256), including effective `GGML_CUDA_POOL_DEBUG`, compile definitions, and CUDA architecture. Then build/run only within an explicitly approved idle-GPU window.
3. Reconcile allocator accounting with device-wide CUDA/NVML readings and the admission estimate. If the existing NVML cadence cannot provide a useful phase comparison, consider event-triggered sampling as a separate diagnostic improvement.
4. Preserve the 512 MiB reserve. Do not change local configuration, admission logic, or safety margins until the missing bytes are identified.
5. Investigate the text-response mismatch separately from scheduler/backend task completion.
6. Keep successful retained-worker SLEEP/WAKE, the newly hardware-accepted sleep-before-unload safeguard, and deterministic recovery evidence distinct from live measured-admission acceptance.
7. Do not mark P4 complete until the reserve is demonstrably respected in a repeatable live test.

## Priority 5 — CUDA temporary-pool allocator separation

**PASS at compiled source-path and representative runtime level.** The tested llama.cpp build used Release, CUDA architecture 61, `GGML_CUDA_NO_POOL_VMM=ON`, and `GGML_CUDA_NO_VMM=OFF`. The exact CUDA compile command contained `-DGGML_CUDA_NO_POOL_VMM`; source inspection confirmed that this excludes the VMM temporary-pool branch and makes `new_pool_for_device()` select `ggml_cuda_pool_leg` for ordinary temporary allocations. Model-weight VMM remains enabled.

The same linked `llama-server` performed representative text and multimodal inference while model-weight VMM SLEEP/WAKE remained operational. The targeted `test-model-vmm-transaction`, `test-cuda-vmm`, and `test-cuda-vmm-fault` CTests passed **3/3**. No per-allocation runtime trace was available, so this is not a dynamic log of every temporary buffer; the compiled selector, allocator implementation, linked backend and representative runtime together establish the allocator route.

No additional P5 validation task remains for the current build/configuration. Preserve the distinction between `GGML_CUDA_NO_POOL_VMM` (legacy temporary pool with model-weight VMM retained) and `GGML_CUDA_NO_VMM` (disables model-weight VMM).

## Priority 6 — Tools/Plugins: design before execution

The local catalog, permission allowlist, dormant grants, API, UI, and hardened storage are implemented. They do not execute code or connect to services. The user has not yet defined the end-user discovery/registration/addition workflow or which integration types should be supported.

1. First compare viable integration types and protocols (for example, built-in adapters, user-supplied HTTP/API integrations, and MCP-compatible servers); decide what users can actually add and what should be supported in the first release.
2. Specify and review a declarative manifest format, including stable identity, versioning, compatibility, publisher/source provenance, requested permissions, and install/update integrity.
3. Define user-facing discovery, registration, installation and removal as separate, explicit workflows; catalog registration must not imply installation or execution.
4. Define credential storage, redaction, rotation, and per-plugin access boundaries before any external connection is implemented.
5. Only after explicit design approval, specify a constrained execution boundary, audit/provenance, timeout/cancellation, resource admission, and worker lifecycle coordination.

No model-initiated tool execution or automatic permission grants should be added as part of this roadmap slice.

## Priority 7 — Library document capabilities

The Library stores and manages TXT, Markdown, and PDF files. Automated/parser evidence is recorded, but the user explicitly deferred the dedicated Library/PDF browser acceptance; do not schedule it until the user reauthorizes it. The chat composer now has a local **Add files** picker alongside image attachment and Attach from Library. Selected TXT/Markdown/PDF files are saved into the Library and attached immediately; text-based PDFs use the existing bounded extraction path. Attachments retain verified durable snapshots in conversation history. The local picker supports up to 4 documents and 128 KiB of extracted text combined, with a 10 MiB source-file cap. PDF extraction is opt-in per attachment and uses the optional pypdf dependency, a 10 MiB source cap, 100-page limit and 128 KiB extracted-text cap. The parser is in-process and does not provide hard CPU/memory isolation.

1. Real pypdf parsing plus encrypted/malformed rejection and the 237-test PDF/conversation/API regression group passed on 2026-12-07. When reauthorized, complete browser acceptance for page/text limits, scanned-file feedback, API snapshots and follow-up after source deletion.
2. When reauthorized, browser-accept the local Add files flow, PDF selection/extraction feedback, text-budget accounting, saved conversation restoration, and confirmation that local uploads are also retained in the Library.
3. If stronger protection against hostile PDFs is required, isolate parsing in a resource-limited subprocess before broadening exposure.
4. Design indexing/search/retrieval separately from explicit attachment. Do not silently inject Library content into prompts.
5. Preserve provenance, source identity, integrity metadata, and bounded context when retrieval is eventually introduced.

## Completed development tooling — detachable Mock Runtime (2026-12-11)

**Status: COMPLETE.** The disposable multi-model Mock Runtime was implemented, automatically tested, and manually accepted. This is supporting development/test infrastructure, not a new product runtime or a change to the active P0–P7 priority order.

The harness lives under `tools/mock_runtime/` and launches the real manager, lifecycle, scheduler, API and WebUI with deterministic in-process workers and synthetic metadata/telemetry. It supports multiple mock models, retained sleeping workers, queue execution, cancellation, startup/wake/inference failures and recovery, constrained resource profiles, projector compatibility fixtures, and session-only `drain_active` / `fair` scheduler policies. Manual launch:

```bash
.venv/bin/python -m tools.mock_runtime --models 4
```

Optional `--scenario normal|constrained|failure|recovery`, `--scheduler-policy drain_active|fair`, and `--port` arguments configure only that disposable session. The launcher creates its own temporary model fixtures, registry, cache, logs, database, attachments, Library and runtime/config directories; serves the normal WebUI/API on loopback; and removes the temporary tree on shutdown. It does not launch llama.cpp, create worker processes, parse real GGUF weights, or allocate CUDA memory.

**Acceptance evidence (2026-12-11):**
- Focused Python suite: **66 passed in 9.16s**, covering the mock runtime, providers, real-manager/API integration, launcher, projector lifecycle and compatibility, scheduler policy ordering, dependency injection, worker pool and multi-model lifecycle.
- WebUI JavaScript syntax check passed; focused chat/WebUI interaction suite: **34 passed, 0 failed**.
- Manual WebUI checks were accepted for active-model selection, visible lifecycle transitions, streaming cancellation, multi-model queue sequences, and projector compatibility visibility in Registry, Manage and Set Projector. The user also confirmed the `fair` scheduler policy behaves correctly.
- The existing Chat-only `Demo model (simulated, no loading)` selector remains independent and unchanged.

**Detachment boundary:** production code retains only the generic `ManagerDependencies` construction seam and the general projector-candidate preview/metadata functionality used by the normal projector UI. The mock harness is not imported by the normal `vramd` runtime, and no mock-specific config option, persistent model record, mock API mode, or normal-UI mock control was added. Keep generic dependency-injection tests; the harness package and its dedicated `test_mock_runtime*` tests are removable development tooling. The mock runtime proves application orchestration against controlled substitutes only. It does not validate real CUDA allocation, driver behavior, physical VRAM telemetry, actual GGUF parsing, model quality, or real multimodal inference.

The temporary plan was reconciled into this roadmap, [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md), and [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md), then retired. This closeout does not change the remaining P0–P7 priorities or their acceptance boundaries.

## Deferred / out of current scope

- Audio/video input, remote image URLs, image streaming, and full OpenAI API parity.
- Simultaneous awake inference workers.
- Automatic Library retrieval or background prompt injection.
- Executable plugins, arbitrary plugin code loading, external service connections, and model-initiated tool calls until separately designed and approved.
- Any return to llama.cpp's built-in sleep endpoint as the primary lifecycle controller.

## Validation policy for this implementation phase

During implementation, add focused regression coverage and keep documentation accurate. Run local tests/build checks only when the user explicitly authorizes the validation session; reserve model loading, inference, and GPU-dependent checks for explicit user approval and a suitable idle-GPU window.

**2026-12-07 Commander validation:** the current checkout passed the full Python suite (**687 passed**), Python compileall, JavaScript syntax checks, all 14 Node helper tests, CLI help/version/config smoke checks, and git diff --check. A separate live GTX 1050 run loaded the registered default model, completed inference, verified automatic SLEEP/WAKE through llama.cpp logs, and confirmed explicit unload-all returned VRAM to baseline while preserving registrations. HTTP API/dashboard asset serving and real optional-pypdf parsing passed non-GPU acceptance. The user manually accepted navigation, model listing, Library file management, image attachment preview/removal, and current layout; deeper conversation and composer workflows remain outstanding. See DEVELOPMENT_STATUS.md for details. See DEVELOPMENT_STATUS.md for evidence and limitations.

### 2026-12-08 validation follow-up

The user's collective Python run reported 826 passed and 15 failed. Implementation fixes and stale test-fixture/assertion updates have been committed for the identified failures. The user's next collective full Python regression run passed: **849 passed in 112.46s** after the model-management help assertion was made insensitive to argparse line wrapping. This closes that validation loop. Remaining Priority 3 work is terminal acceptance of interactive TTY behavior, shell completion/history in a real terminal, help/error guidance review, and piping/redirection checks. No builds, model loads, inference, or GPU operations were performed during this repair pass.

## 2026-12-08 — Final two validation fixture corrections

- The next user-run full suite reported 843 passed and 2 failed.
- Updated the config-list test manager to provide the current value for `worker_max_parallel_requests`, which the human-readable renderer correctly displays when present.
- Updated the lifecycle controller fixture so its cache mock returns an empty cached-model inventory by default. This matches the real cache interface used by unload cleanup.
- These are fixture corrections only; production behavior was not changed in this pass.
- No tests, builds, model loads, or GPU operations were run. Awaiting the user's next collective validation run.


### CLI model-load progress visibility

Interactive lifecycle progress now uses a bold bright-cyan status line with a visible marker, while continuing to update in place. Redirected output remains plain and line-oriented. `--no-color`, `NO_COLOR`, and dumb terminals disable ANSI styling.


### Interactive shell help syntax

The shell's root help now shows prompt-level syntax (`vramd> <command> ...`) instead of executable invocation syntax. Inside the shell, commands may be entered with or without the optional `vramd` prefix. `-h COMMAND` and `--help COMMAND` are normalized to `COMMAND --help`, avoiding argparse's root-help precedence. The executable's own root usage remains unchanged.


## 2026-12-08 collective regression confirmation

- The user's full local Python suite passed: **859 passed in 111.95s**. This confirms the recent CLI help, cache feedback, tilde path-completion, and shell-help assertion corrections alongside the existing regression suite.
- This is Python-suite evidence only; it does not replace pending browser, interactive TTY, live-model, or GPU acceptance. No remote tests or hardware operations were performed.


### 2026-12-08 — Accept all SSE line-ending forms

The browser SSE consumer now recognizes LF, CRLF, and CR event separators, including CRLF pairs split across network chunks. This follows the EventSource framing rules and prevents otherwise valid streams from being reported as interrupted when an intermediary or server uses CR-only line endings. Streamed and non-streamed response-body paths share the same normalization behavior. Regression tests cover chunked CR-only streams and the non-readable-stream fallback. Tests have not been run; include them in the next collective Node/Python validation. No browser, model, or GPU checks were performed.


### 2026-12-08 — Finish SSE streams promptly and validate framing fixtures

The stream reader now cancels its underlying response body as soon as the `[DONE]` event is received, rather than waiting for the server to close the connection. This prevents a completed answer from remaining pending when an upstream stream keeps the connection open. Regression coverage verifies cancellation on `[DONE]`, CR-only separators, CRLF split across chunks, and the response-text fallback. The CR-only fixtures were also corrected to contain actual carriage-return characters. Tests have not been run; include the Node streaming suite in the next collective validation.


### 2026-12-08 — Conversation reset and deletion race guards

New Chat now invalidates an in-progress conversation restore only after all conditions that can reject the reset have passed. Deleting the active conversation is blocked while a chat request, conversation restore, or attachment read is active, preventing destructive history changes from racing active work. Focused source regression coverage has been added; validation and browser acceptance remain pending.
The active-conversation deletion guard also covers saved-prompt edit mode, preventing a successful delete followed by a rejected reset.


### 2026-12-08 — Reconcile stale full-suite assertions

The user's full Python suite reported **875 passed and 3 failed**. All three failures were stale test expectations: one static-asset assertion referenced the former combined model-action guard, and two database assertions expected schema version 3 rather than the current schema version 4. The assertions were updated to match the current guarded click handler and schema. The user reran the three affected tests and all **3 passed in 4.19s**. A full-suite rerun after these corrections remains pending; this does not change the earlier 870-Python/22-Node clean checkpoint or constitute browser/hardware acceptance.


## 2026-12-09 consolidated acceptance closeout

This entry records the state before the WebUI redesign was completed later on 2026-12-09. Its WebUI status below is historical; the current redesign acceptance is recorded in Priority 1 above.

The temporary session runbook has served its purpose and has been removed. Durable results and current limitations are consolidated in [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md).

- **Automated regression:** Python 889/889; Node 43/43; compileall, CLI help, config validation, and read-only JSON smoke checks passed.
- **CLI/TTY:** full acceptance passed, including Tab/history, permissions, Ctrl-C behavior, and piped output.
- **P4:** deterministic MTMD recovery tests passed 121/121 and live multimodal SLEEP/WAKE passed, but live measured admission remains blocked because device-wide phase telemetry crossed the 512 MiB reserve and disagreed with the one-second sampler. The two exact-text smoke requests returned `.` rather than `OK`.
- **P5:** allocator separation passed at compiled source-path and representative runtime level; three VMM CTests passed.
- **WebUI:** this 2026-12-09 closeout predates the completed redesign. The user subsequently reported that the redesigned interface was reviewed and the necessary visual/interaction tests were completed in its dedicated session. See Priority 1 and DEVELOPMENT_STATUS.md for the current user-reported acceptance record.
- **Library/PDF:** browser acceptance remains deferred by user choice.

The user's local `config/default.toml` values were preserved during validation. No test-session runbook is maintained as a permanent document.
