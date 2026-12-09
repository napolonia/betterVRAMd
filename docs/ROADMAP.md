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

**Latest automated regression baseline (2026-12-09):** full Python suite **889 passed in 111.80s**; Node suite **43/43 passed**; Python compileall, root and all command-group CLI help, configuration validation, and read-only model/resource/queue/cache JSON checks passed. The focused deterministic MTMD recovery/lifecycle groups passed **121/121**. Full interactive CLI/TTY acceptance passed. These automated and CLI results are distinct from live hardware and browser acceptance.

**Live hardware:** the Qwen3.5 4B + matching BF16 mmproj worker loaded at automatic placement (22/33 GPU layers), completed multimodal inference after manager-controlled SLEEP/WAKE and MTMD reconstruction, and unloaded cleanly. However, llama.cpp's device-wide phase telemetry reached **3683.92 MiB used / 411.95 MiB free**, crossing the configured 512 MiB runtime reserve by **100.05 MiB**. The external one-second sampler reported a much lower peak; the discrepancy remains unresolved. Two exact-text requests returned `.` instead of `OK`. Therefore P4 live measured admission is **not accepted** and text-response correctness failed in that run.

**CUDA allocator separation:** P5 is **PASS at compiled source-path and representative runtime level**. The compiled backend uses `GGML_CUDA_NO_POOL_VMM=ON` while model-weight VMM remains enabled; source-path inspection confirms ordinary temporary allocations route through `ggml_cuda_pool_leg`. The same linked server performed representative inference and model-weight SLEEP/WAKE, and the three targeted VMM CTests passed 3/3. No per-allocation runtime trace was available.

The WebUI redesign is implemented and the user reports completing its visual/interaction review and necessary tests in the dedicated 2026-12-09 session. Earlier pre-redesign New Chat/history and refresh-draft failures are historical findings, not current open redesign defects. The current user-reported acceptance is distinct from the 2026-12-09 numeric automated baseline (889 Python / 43 Node), which predates the final redesign. Dedicated Library/PDF browser acceptance remains deferred by user choice; backend/API capability gaps remain deferred rather than represented as working UI actions. See [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) for the consolidated design and evidence.

Implemented source includes the persistent model registry, default-model selection, per-model workers, retained sleeping workers, manager-controlled SLEEP/WAKE, unload/reload recovery, resource admission with an opt-in GPU budget overcommit policy, queueing and cancellation, text SSE, capability-aware Thinking, multimodal image input, persistent conversations, managed image attachments, the local Library, explicit TXT/Markdown/PDF text Library attachments, persistent configuration overrides, schema-driven Settings, CLI configuration/per-load overrides, ASCII-oriented CLI output, and a permissioned but non-executable Tools/Plugins catalog.

Live Qwen3.5 + matching BF16 mmproj acceptance has demonstrated text and image inference after fresh load and repeated SLEEP/WAKE, Thinking separation, streaming, request cancellation, conversation restoration, and explicit unload. This does not imply every dashboard control or every failure path has live browser/hardware acceptance.

## Priority 0 — Chat completion safety and conversation recovery

**High priority; user-reported failure mode identified on 2026-12-07.** A conversation can become unusable when the model emits Thinking/reasoning but exhausts the available context/generation capacity before producing a final answer. A newly created conversation can still infer successfully, indicating that this is not necessarily a global worker or queue outage.

Source tracing on 2026-12-08 confirmed that the custom llama.cpp fork derives reasoning start/end markers from the active chat template and accepts a request-level reasoning token budget. betterVRAMd calculates and forwards a bounded budget, records it on scheduler requests, and treats chat results with no final answer as incomplete conversation turns, including empty results with no emitted reasoning. The subsequent Commander session verified the actual loaded Qwen3.5 worker's reasoning-channel, Thinking-toggle and reasoning-budget capabilities. Thinking ON produced a final answer with a 256-token reasoning budget; Thinking OFF produced a final-only answer. A deliberately oversized prompt returned a distinct context-overflow error, and a smaller follow-up in the same conversation succeeded. An interrupted SSE turn retained partial output and a same-conversation retry succeeded. The latest full Python automated checkpoint is **889 passed in 111.80s**; the Node checkpoint is **43/43 passed**. The 889-test run is Python-only and does not replace browser, full TTY, or hardware acceptance. Full application browser restoration and the broader interruption/retry matrix remain pending.

Detailed design and fork-specific implementation notes are maintained in [CHAT_REASONING_BUDGET.md](CHAT_REASONING_BUDGET.md), including current implementation state, defaults, limitations, and the remaining acceptance sequence.

1. Source tracing is complete for the main request/stream path. The backend rejects a prompt that still cannot fit after older-turn trimming with a specific context-window error. The API now preserves this as `context_overflow` in streaming and non-streaming Chat instead of collapsing it into a generic inference failure; generation ending at its token/context limit remains a completed-but-incomplete turn. Verify both behaviors against the user's local server binary and model in the authorized acceptance session.
2. API persistence now classifies any completed chat result without a non-empty final answer as `incomplete`, retaining available reasoning and partial output. This includes empty results with no reasoning, which previously could appear as a completed blank assistant message. Verify durable turn reconciliation and request-history restoration for all terminal states.
3. The Chat UI now keeps the composer usable and restores incomplete turns with a clear status. Verify same-conversation follow-up after both live completion and page reload.
4. The browser excludes unanswered incomplete/interrupted pairs and failed/cancelled pairs with no partial answer from subsequent model context while keeping them visible in the transcript; useful failed/cancelled partial output remains available. The live streaming error/cancellation path now applies the same rule immediately, without requiring a page reload. It also retains context-omission accounting when a submitted request fails. Request-history restoration and saved-conversation restoration also treat whitespace-only failed output and completed empty answers as unanswered. The persistent `/turns` API applies the same policy when rebuilding context from SQLite, preserving earlier complete exchanges. Interrupted-turn restoration now has distinct user-facing recovery text. Regression coverage in `tests/test_conversation_api.py` covers incomplete-turn follow-up, terminal-outcome context rules, and retry after a pre-queue submission failure; the full Python suite passes. Context trimming treats each completed user/assistant exchange atomically, and Node regression coverage includes image-byte-budget trimming plus preservation/exclusion of image and Library attachment content across failed turns; the full Node regression suite passes. Source inspection confirms saved-conversation restoration hydrates managed image references before rebuilding in-memory context. Full application browser acceptance of restore, attachment recovery, and follow-up behavior remains outstanding.
5. Initial budget calculation and native/multimodal llama.cpp request propagation are implemented. Defaults are 256 reasoning tokens, a 128-token minimum answer reserve, and an 8-token forced-transition reserve; the effective cap is `min(configured_cap, max_tokens - answer_reserve - transition_reserve)`, clamped at zero. Verify the sampler actually forces the template-specific transition and that final-answer generation continues within the unchanged total `max_tokens`.
6. The Chat UI displays the effective configured cap and answer reserve. The custom llama.cpp fork reports `supports_reasoning_budget` only when its active template parser supplies both start and end tags; betterVRAMd sends the cap only when that capability is true. The local fork now matches `ec3cab9ef`, the server target was rebuilt, and the template capability unit test passes. Confirm capability reporting and forced transitions for the actual loaded model template, and verify unsupported templates degrade safely.
7. Regression tests cover budget arithmetic, manager request assignment (`tests/test_manager_reasoning_budget.py`), llama.cpp native/multimodal payload forwarding, reasoning-only and empty-answer API results, distinct streaming/non-streaming context-overflow errors, streamed incomplete markers, and persistent API follow-up after an incomplete turn (`tests/test_conversation_api.py`). An earlier clean automated checkpoint passed **870 Python tests** and **22 Node tests** across the request-history/streaming/Markdown suites. This is historical evidence, superseded by the 2026-12-09 collective checkpoint of **889 Python tests** and **43 Node tests** recorded above; the counts represent different runs and must not be combined or treated as equivalent. Exact local llama.cpp binary/model-template behavior and full application browser acceptance remained outstanding at the earlier checkpoint.

Acceptance: a context/budget-exhausted reasoning turn is reported as incomplete and recoverable, its conversation remains open to new prompts, and the model has a supported path to produce a final answer within the overall generation/context limits. Genuine worker/runtime failures remain clearly distinguishable and retain their existing recovery behavior.

Priority 0 diagnostic follow-through: Monitoring request details now label empty-answer results as incomplete whether or not Thinking was emitted; reasoning-only results retain their more specific explanation. Source regression coverage is committed and awaits collective validation.

## Priority 1 — WebUI redesign closeout and remaining acceptance

**The redesign itself is complete and user-reviewed.** The user reports that the visual/interaction review and necessary tests were completed in the dedicated 2026-12-09 session. Do not reopen the retired temporary design specification or repeat pre-redesign defects as current work. The exact manual test matrix and per-scenario outcomes were not supplied for this documentation pass, so this is recorded as user-reported acceptance rather than an independently reproduced browser-test report.

The settled interface is recorded in [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md). Its main decisions are:
- Chat is the fresh-load destination, with a persistent expandable sidebar and separate History/New Chat.
- Chat Configure is one shared panel with **Chat**, **Model**, **Tools**, and **Advanced** tabs.
- Settings is a centered modal with configuration-backed categories; the Runtime settings panel is hidden outside relevant categories and persistent runtime-default saving is at the bottom of its form.
- Monitor opens a contextual right-side drawer; full Monitoring remains a separate operational workspace.
- Models Registry and Load are distinct destinations; Tools/Plugins has Discover / Add, Registry, and Manage / Activate destinations.
- Supported images are stored in Library and can be explicitly attached; browser-local draft recovery is implemented.
- No unsupported backend/API behavior is fabricated.

The following remain outside the completed visual redesign and should be tracked as capability or separately authorized acceptance work, not as reasons to keep the temporary design file:

1. **Conversation archive:** unavailable because the conversation API has no archive operation.
2. **Chat system instructions, separate context overrides, and custom response formatting:** unavailable because the current Chat API does not expose them.
3. **Executable Tools / Plugins, external discovery/installation/connections, and model-initiated tool calls:** deferred pending separate product design, security review, and Priority 6 work. The current catalog remains metadata and dormant permission state only.
4. **Library search/indexing/retrieval:** deferred until search scope and API behavior are designed. Automatic prompt injection remains out of scope.
5. **Application Restart:** disabled until a supported supervisor/restart operation exists. Exit remains an orderly shutdown.
6. **Terminal streaming and safe log reading:** unavailable until bounded API endpoints exist; do not expose shell or arbitrary filesystem access.
7. **Library/PDF browser acceptance:** remains deferred by the user's explicit earlier decision. Do not schedule it without renewed authorization.
8. **Operational/browser acceptance beyond the redesign review:** any later changes to live model lifecycle, failure recovery, or API behavior must retain their own acceptance evidence and must not be inferred from visual review alone.

The latest consolidated automated baseline remains 889 Python tests and 43 Node tests, with full CLI/TTY acceptance recorded as PASS. Those numeric results predate the final WebUI redesign and must not be relabeled as post-redesign automated results. The user-reported WebUI review is recorded separately.

## Priority 2 — Monitoring and operational visibility

1. Preserve selected request/queue diagnostic details while background polling refreshes the Monitoring workspace; avoid resetting expanded/selected request context when the underlying list is refreshed. (Implemented.)
2. Make request lifecycle transitions, worker/model state, and resource snapshots understandable without duplicating the global status bar. A dedicated Monitoring runtime overview now surfaces manager state, active/default model, retained/awake/sleeping/quarantined worker counts, the configured sleeping-worker retention limit, per-worker state/process diagnostics, and lifecycle errors separately from memory meters and request history; browser acceptance remains pending.
3. Ensure empty, stale, unavailable, and failed telemetry states are distinguishable and recoverable. Independent endpoint refresh, stale-endpoint reporting, and manual refresh are implemented. The RAM/VRAM cards reject missing or incomplete measurements instead of presenting them as zero usage. Each card now distinguishes live, stale last-known readings, and unavailable/incomplete telemetry; stale readings retain their last-success timestamp and explain the failed refresh. Source changes and regression coverage are included in the latest full Python regression baseline (**889 passed**). Browser acceptance remains pending.
4. Keep operational diagnostics separate from persistent conversation history. The Monitoring refresh control now announces manual refresh activity, disables duplicate refreshes, and exposes workspace busy state to assistive technology; background polling avoids repeatedly announcing successful refreshes and only announces a recovery after an error; focused regression coverage is included in the latest full Python regression baseline (**889 passed**). Request details also expose the scheduler's effective Thinking budget, backend finish reason, prompt/generated-token usage with missing counts shown as unavailable rather than zero, and an explicit incomplete label when reasoning exists without a final answer, making reasoning-budget outcomes diagnosable without opening persistent conversation history; focused regression coverage is included in the latest full Python regression baseline (**889 passed**).

Acceptance: polling does not collapse or replace the user's selected diagnostic context; changing requests or leaving the workspace behaves predictably; API errors use the shared actionable error contract.

## Priority 3 — CLI parity and terminal acceptance

The CLI has a substantial ASCII/JSON/quiet output foundation, shell history/completion, configuration editing, per-load GPU/context/parallel-slot/thread overrides, estimate-only load/resource paths, and explicit unload-all behavior. The full Python/Node automated baseline passed, and the interactive TTY acceptance is now **PASS**: command dispatch, help, Tab completion, Up-arrow history, history directory/file permissions, command-specific help, Ctrl-C recovery, and piped/non-TTY output were exercised. Session 31 also exercised explicit model load/unload and inference in the persistent shell. No separate CLI acceptance session remains open.

1. Audit command help, argument names, defaults, and error guidance across model, resource, queue, config, cache, run, and chat commands. The interactive shell's Tab completion now includes its built-in help, exit, and quit commands as well as argparse commands/options; Queue history/cancellation descriptions are aligned with lifecycle behavior; human-readable queue history uses a compact operational summary with the actionable `req_id` field matching `queue cancel`, while JSON retains the full `request_id` metadata. Shared GPU policy validation is used by model load and resource estimate. Model load resolves unique case-insensitive registered-name prefixes (including exact names) consistently in interactive, JSON, and non-interactive use; ambiguous prefixes offer a numbered interactive choice and remain prompt-free errors in JSON/non-interactive use; focused regression coverage now explicitly checks the non-TTY no-prompt path. Run now documents the required positional prompt with copyable quoted examples. Both `run --predict` and `chat --predict` reject zero and negative token limits at argument parsing, `queue cancel` rejects non-positive request identifiers, and model-load/resource-estimate context, parallel-slot and thread overrides are range-checked before manager startup; positive-limit parser regression coverage is part of the current CLI test suite; model load and resource estimate include common option examples, and run/chat model defaults are described as active model followed by default model. Help-output regression coverage is included in the current Python suite; the latest full run passed 889 tests. Model registration help now labels the GGUF path, explains that registration does not load weights, and documents the optional projector plus the subsequent load step; resource estimates label their model argument, and queue cancellation identifies the request ID source. New help assertions cover these explanations and normalize wrapped terminal output before matching phrases. Model info, inspect, default, unload, and unregister now identify their MODEL argument and explain the active-model/all-resources distinction for unload. New parser-tree coverage checks that every leaf command exposes the same --debug/--no-debug/--no-color/--quiet switches, and verifies the model-load estimate and required run-prompt help text. Existing `model load --estimate` coverage verifies that GPU/context/parallel-slot/thread overrides reach the estimator; new cases additionally verify that omitted model names resolve through the configured default and that invalid `--force --estimate` is rejected before model lookup, estimate, or load/wake.
2. Confirm default-model chat works without `-m`; explicit load/unload and `model unload all` retain their documented semantics. The CLI continues to pass an omitted model through to the manager, which resolves active model first and persisted default second; focused regression coverage now checks that contract and the chat help documents `/file` and `/image`.
3. Ensure JSON output is stable and contains no progress/banner text; quiet mode preserves answers, results, JSON, and errors. Set-valued fields are serialized in deterministic sorted order, and strict JSON now rejects NaN/Infinity rather than emitting non-standard numeric tokens. Model-load JSON mode suppresses console lifecycle logs and lifecycle progress so stdout contains only the JSON result.
4. Ensure redirected/non-TTY output has no terminal control sequences and preserves complete values; interactive TTY progress remains concise. Redirected table and lifecycle output have regression coverage that checks actual carriage-return and ANSI escape characters; the management shell and interactive chat now omit banners, prompts, and chat-only notices when stdin is not a TTY so piped output stays clean.
5. Complete shell completion/history/permissions, cancellation exit-code, and piping/redirection acceptance. Readline completion now includes root shell built-ins and filesystem paths for `model register PATH`, `model register ... --mmproj PATH`, and the optional GGUF path accepted by `model load`, including when load options precede the path; tilde-prefixed home paths are preserved in returned candidates. File suggestions are restricted to `.gguf` entries while directories remain navigable. Focused regression coverage checks path filtering and avoids suggesting a second positional model path. Non-TTY shell/chat decoration suppression and redirected-output/strict-JSON regression coverage are included in the current Python suite; the latest full run passed 889 tests. Queue help now accurately describes all request states and cooperative running-request cancellation. Interactive-shell syntax errors, unknown/incomplete commands, disallowed commands, argparse failures, and non-zero command results now go to stderr; recoverable command failures remain inside the shell but set its eventual process exit status to non-zero. Cancellation status 130 is preserved when a command is interrupted or Ctrl-C is pressed at the shell prompt, including when application shutdown subsequently reports an error; Ctrl-C at the chat prompt now also returns 130, while EOF remains a normal exit. Shell history now opens existing files without following symlinks, verifies the opened object is a regular file, restricts it to mode 0600, and saves through a private temporary file plus atomic replacement; regression coverage includes pre-existing and swapped symlinks. The unique case-insensitive prefix resolver now passes the canonical registered name to the manager. Focused regression coverage is included in the latest full Python regression baseline (**889 passed**).

6. Interactive CLI chat now accepts `/file PATH` for local TXT, Markdown and text-based PDF documents, alongside `/image PATH`. Attachments are included in the next user turn and retained in chat history; `/clear` removes pending attachments and history. The same four-document / 128 KiB combined extracted-text budget applies across the conversation, with a 10 MiB source-file cap and the existing 100-page PDF/no-OCR behavior. Focused regression coverage is included in the latest full Python regression baseline (**889 passed**).

Acceptance: **PASS for the current CLI/TTY scope.** Future CLI changes should retain the same automated and terminal regression coverage.

## Priority 4 — Multimodal resource accounting and recovery

**Lifecycle and deterministic recovery are demonstrated; conservative live measured admission remains BLOCKED.** The estimator/admission regression group passed **19 tests** and Python compileall passed. The estimate-only Qwen3.5 + BF16 mmproj check selected **22/33 GPU layers**, estimating **3302 MiB VRAM** against **3344.75 MiB available**, with the mmproj included in the no-allocation measurement.

The live Qwen3.5 + BF16 mmproj run reached worker-ready state at 22/33 GPU layers. It passed retained-worker SLEEP/WAKE, MTMD release and reconstruction, multimodal inference after WAKE, explicit unload, and cleanup. The same worker remained alive across SLEEP/WAKE. Deterministic MTMD reconstruction-failure/quarantine/cleanup tests passed **121/121** across the focused lifecycle modules; these are test-double paths, not live GPU failure injection.

**Measured-admission failure:** llama.cpp device-wide phase telemetry reported 3635.92 MiB used / 459.95 MiB free after initial MTMD initialization, 3633.92 MiB / 461.95 MiB free after WAKE reconstruction, and **3683.92 MiB / 411.95 MiB free** during image inference. The final reading crossed the configured 512 MiB runtime reserve by **100.05 MiB**. The external one-second `nvidia-smi` sampler reported a lower maximum of 3082 MiB used / 926 MiB free. This telemetry discrepancy is unresolved; the earlier 3771.92 MiB used / 323.95 MiB-free peak is also unexplained. Two text smoke requests returned `.` instead of exact `OK`, despite scheduler/backend completion.

Next work:
1. Reconcile llama.cpp device-wide phase readings, external GPU sampling, and betterVRAMd's admission accounting. Identify allocations missing from the estimate and establish a conservative margin without weakening the configured reserve.
2. Investigate the text-response mismatch separately from scheduler/backend task completion.
3. Keep the successful retained-worker SLEEP/WAKE and deterministic recovery evidence distinct from live measured-admission acceptance.
4. Do not mark P4 complete until the reserve is demonstrably respected in a repeatable live test. Do not alter the user's local config to force acceptance.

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
