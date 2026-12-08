# Development status

**Snapshot:** 2026-12-08

**Latest full Python regression run (2026-12-08, user-run local WSL checkout):** `.venv/bin/python -m pytest -q` passed **889 tests in 111.16s**, with no failures. The four focused dashboard/manager/multi-model/SLEEP-WAKE modules immediately beforehand passed **175/175 in 1.71s**. This supersedes the earlier 880-pass/9-failure checkpoint and the intermediate 882/859/875/849/etc. historical runs; the nine failures were resolved with test-only fixture/assertion corrections, not production changes. The latest Node checkpoint remains **43 passed** from its separately recorded run; Node was not rerun as part of this 889-test Python command. Browser, full TTY, and P4 resource-admission behavior remain separately pending/partial as recorded below. See [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md), Session 25.  
**betterVRAMd evidence baseline:** earlier user-verified checkpoints remain recorded below (including 6dc47f8 and 0957b5a). The branch has since advanced through the chat-first WebUI, Queue workspace, API hardening, SQLite conversation storage, managed attachments, conversation CRUD/message/text-turn routes, and startup reconciliation. On 2026-12-06, the user validated the API server + conversation API + managed attachment suites after HTTP attachment transport and multimodal turn submission: **155 passed in 73.30s**; Python compileall passed. The wider conversation/database/attachment/API/queue/API-server suite had previously passed **176 tests in 70.78s**, and configuration validation passed.
**llama.cpp source baseline reviewed:** c3cbdee (branch bettervramd-vmm; llama-server and test-server-component build verified, 1/1 test passed)

This document is the current status source. A feature is not considered verified merely because its source exists.

## Status vocabulary

- **Implemented:** source path exists and has been reviewed.
- **Mock-tested:** tests use controlled substitutes; no live backend/model is implied.
- **Build-verified:** the relevant target compiled at the recorded commit/configuration.
- **Runtime-verified:** the actual worker/model path completed under recorded conditions.
- **Partially accepted:** some hardware behavior was observed, but the complete user-visible requirement was not demonstrated.
- **Unverified / pending:** evidence is missing or the latest changes have not been tested.

## GPU budget overcommit

The WebUI now exposes a session-only **Allow GPU budget overcommit** switch, off by default. When enabled and GPU telemetry is present, model placement may exceed betterVRAMd's effective VRAM budget, including the configured VRAM cap and free-memory reserves. RAM admission and KV/recurrent-state estimation safeguards remain enforced. The reported estimate and effective budget are not falsified; the estimate carries a warning that CUDA allocation may fail if physical free VRAM is insufficient. Source and regression coverage are implemented, but this change has not been tested, browser-accepted or exercised on hardware.

## Measured-memory admission (Priority 4)

The measured-admission source has been reviewed against the current worker launch path. Automatic GPU-layer reduction uses a copied `ResourceBudget` and restores the original allocatable RAM/VRAM limits in a successful returned estimate; a regression test now covers this invariant. Relative `llama-fit-params` paths are anchored to the configured project root rather than the process working directory, and missing configuration no longer resolves to the current directory. The helper invocation now includes the configured CUDA device index.

Context size and parallel slots were already shared between estimation and worker launch; thread overrides were not. Effective threads now flow through manager estimates, lifecycle admission, load/reload, and retained-worker WAKE revalidation. WAKE still requires the fresh estimate to be feasible at exactly the retained GPU-layer count. The optional `llama_cpp` field remains last in `ModelMemoryEstimate`, preserving the existing positional constructor shape.

Regression coverage was added/updated in `tests/test_llama_estimator.py` and `tests/test_measured_memory_admission.py`. The first focused run produced **18 passed, 1 failed** because the `FakeWorker` fixture lacked the `process` attribute used by the retained-worker guard; `compileall` passed. The fixture-only correction was committed as `a55b6b9` and the focused retest remains pending. No successful post-correction compile, full-suite, live-model, or hardware result is claimed. P4 remains blocked pending the bounded validation checkpoint in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).

## Chat follow-up and reasoning completion safety

Implicit Chat/API inference prefers the active model worker and uses the persisted default only when no model is active. The Chat picker hint and Thinking capability selection follow the same active-first rule. During the 2026-12-08 Commander session, the loaded Qwen3.5 worker completed a final-only response with Thinking disabled; the earlier reported Thinking-off failure did not reproduce in this tested path. Broader model/template and browser coverage remains open.

The bounded reasoning-budget work is approved Priority 0 scope. The persistent `/v1/conversations/{id}/turns` context builder, browser restoration, live streaming error/cancellation handling (including omission-count retention after submitted failures), and request-history restoration for whitespace-only failed output omit incomplete/interrupted exchanges and failed/cancelled exchanges with no partial answer from future model context, while retaining useful partial output. Earlier completed exchanges remain intact, and restored interrupted turns explain that the application restarted. The browser keeps incomplete turns visible but excludes unanswered user/assistant pairs from subsequent model context. Configurable reasoning, answer-reserve and transition-reserve settings calculate and record a per-request cap without increasing `max_tokens`; native and multimodal chat forward it only when the custom server reports `supports_reasoning_budget`. Reasoning-only/no-final-answer outcomes are marked incomplete and recoverable. The 2026-12-08 Commander session subsequently verified the actual local worker's reasoning-channel, Thinking-toggle, and reasoning-budget capabilities; Thinking ON completed with a final answer under the configured budget, Thinking OFF returned a final-only answer, context overflow returned a distinct HTTP 400 and allowed a same-conversation follow-up, and an interrupted SSE turn retained partial output and allowed retry. The collective automated checkpoint is now 882 Python and 43 Node tests passed, but that run predates the later measured-memory admission patch. Full application browser restoration and the broader interruption/retry matrix remain pending. See [CHAT_REASONING_BUDGET.md](CHAT_REASONING_BUDGET.md) and Priority 0 of [ROADMAP.md](ROADMAP.md) for acceptance requirements.

## betterVRAMd application

| Area | Current status | Evidence / limitation |
| --- | --- | --- |
| Persistent conversations and image attachments | Backend and browser integration implemented; focused API/Node validation recorded; full browser acceptance pending | Versioned SQLite schema v4 stores stable conversations, ordered messages and conversation-scoped attachment metadata. The manager lazily owns the database and bounded image attachment store under ~/.local/share/vramd/. CRUD, managed JPEG/PNG/WebP upload/read/delete, multimodal turn resolution across current and prior messages, queue-backed turn submission, startup reconciliation, and persistent chat-completions integration are implemented. The browser lazily creates conversations, persists streamed text and non-streaming image turns, restores saved text and managed images, and supports sidebar selection, rename and deletion. The API stores user messages before inference and assistant completion/failure/cancellation outcomes afterward; duplicate client message IDs are rejected. On 2026-12-07, the user ran the focused conversation/API/attachment suite: **158 passed in 78.41s**. On the subsequent UI hardening commit, `node --check vramd/web/app.js` and the Node streaming (3), Markdown renderer (2), and request-history (9) suites all passed (14 Node tests total). A mismatch between upload response `attachment_id` and the browser's expected `id` was corrected in both the composer and regression test. Failed/cancelled submitted turns now remain in the in-memory user context so a follow-up prompt does not omit the preceding user message. Saved-conversation restoration now hydrates all managed images before replacing the visible transcript, discards stale asynchronous loads when a newer conversation is selected, and blocks chat submission until restoration completes; New chat invalidates pending restores. A focused source regression test was added. On 2026-12-07, the user ran `tests/test_dashboard_feedback.py`, `tests/test_conversation_api.py`, and `tests/test_conversation_attachments.py`: **56 passed in 12.78s**; Python `compileall`, `node --check vramd/web/app.js`, and all 14 Node request-history/streaming/Markdown-renderer tests passed. End-to-end browser workflows remain unverified. No model/GPU work was required. |
| Local document Library and explicit chat attachments | Storage and explicit TXT/Markdown/PDF text attachment implemented; mocked PDF unit/API coverage passed; live parser and browser acceptance pending | Separate lazy-managed SQLite metadata store and private file storage; TXT, Markdown and PDF upload/list/metadata/content/delete API; browser upload/list/preview/download/delete and paginated browsing. The chat composer explicitly supports TXT/Markdown and text-based PDFs from the Library, and now also exposes a local **Add files** picker alongside image attachment. Local document selections are saved into the Library and attached immediately, reusing the existing verified text/PDF extraction and conversation snapshot path. The picker enforces the existing four-document, 128 KiB extracted-text and 10 MiB source limits. Focused source regression coverage was added but has not been run; browser acceptance is pending. PDF extraction uses optional `pypdf`, a 10 MiB source-file cap, 100-page limit and 128 KiB extracted UTF-8 text limit; encrypted, malformed, empty and scanned/image-only PDFs are rejected, with no OCR. The API verifies Library metadata, stores server-generated extracted-text snapshots and a separate digest, and supports follow-up turns after the original PDF is deleted. Client-supplied snapshots remain rejected. The parser runs in-process, so input/page/output bounds are not a hard CPU/memory sandbox for malicious PDFs. Optional dependency: `pip install -r requirements-pdf.txt`. Existing Library evidence: user ran `tests/test_library.py`: **20 passed in 4.37s** before PDF changes. The consolidated local run on 2026-12-07 included the Library PDF unit/API/conversation coverage and passed as part of the full 687-test Python suite. The optional pypdf package is not part of the base environment. On 2026-12-07, pypdf 6.21.4 was installed into a temporary directory (not the project venv) and exercised against generated valid, encrypted, and malformed PDFs; real text extraction and encrypted/malformed rejection passed. Browser attachment acceptance remains pending. No automatic indexing or retrieval is implemented. |
| WebUI application experience | Chat-first shell and refinement source implemented; focused automated tests passed; browser acceptance pending | Composer-level Thinking remains capability-gated; Tools menu honestly reports no executable integrations yet. The Tools/Plugins workspace now presents the permissioned local catalog and dormant grants, with explicit catalog-only status and no execution claim. The Monitoring workspace now has a dedicated runtime overview for manager state, active/default model, retained/awake/sleeping/quarantined worker counts, the configured sleeping-worker retention limit, per-worker state/process diagnostics, and lifecycle errors, separate from memory meters and request history. Missing/incomplete RAM or VRAM measurements render as unavailable rather than zero usage. Each memory card now shows Live, Stale, or Unavailable freshness; when the resource endpoint fails, a last-known reading remains visible only with an explicit stale label, its last-success timestamp, and the refresh error. Focused source regression coverage was updated but not run; browser acceptance remains pending. Settings are vertically grouped into explanatory rows, and now include a schema-driven advanced configuration editor covering every non-secret, non-internal schema field with session-only, restart-required, or internal disposition. The inventory is served by GET /v1/config/schema and shares the manager's runtime-editable allowlist; the API bearer-token file path is exposed as metadata while token contents remain redacted. Models view recursively scans the configured model_directory on initial load or an explicitly entered alternate directory; candidates are selectable for explicit registration, projector ambiguity is reported, symlink targets escaping the selected root are excluded, and manual path entry remains advanced fallback. Scanning does not register/load models. New discovery directories are not persisted; the runtime config endpoint remains session-only. Settings now expose the estimate safety multiplier (1.15 default; 1.0 allowed), show the live VRAM budget formula/effective budget, provide explicit Apply state/scope feedback, and report estimate-versus-budget reasons for GPU placement rejection/fallback. Numeric steps align with schema precision. The chat-first shell, discovery, and composer refinements have focused automated coverage: on 2026-12-06, `tests/test_dashboard_feedback.py`, `tests/test_model_registry_persistence.py`, and `tests/test_api_server.py` passed together (**137 passed in 50.77s**); `node --check vramd/web/app.js` passed. The full Python suite later passed **472 tests in 63.76s** on commit `0957b5a`, verifying the Settings/VRAM policy slice. The standalone Markdown browser fixture passed **17 checks** in headless Chrome. The user browser-accepted composer model/Thinking placement and keyboard behavior; the follow-up auto-grow/fixed Send sizing is awaiting local validation and browser acceptance. Chat-first navigation/responsive behavior and the new model-load progress UI still require browser acceptance. No hardware/model validation is implied. See ROADMAP.md Priorities 5 and 6. |
| CLI interface | ASCII/JSON/quiet output, shell history/completion, configuration editing and per-load overrides implemented; 687-test suite and CLI smoke checks passed; live default-model load/inference/SLEEP/WAKE/unload passed; browser and full TTY acceptance pending | Added shared panel/table rendering and normalization for mappings, dataclasses, enums and paths. Status, model, resource, queue, config, cache, and version commands use structured output where applicable and expose `--json`; leaf commands accept `--no-color` (plain output is the current default). `run`/`chat` render concise Reasoning/Response/Assistant channel labels without large separators; model load reports actual backend lifecycle stages to stderr; the interactive shell opens with a structured command panel that lists every in-shell command (including version, run, chat, and cache); a regression test was added for command discovery, with validation pending. The model-load callback signature was checked against the manager implementation and is supported. Table rendering now shortens oversized cells to fit a detected TTY width while preserving complete values for redirected output; a narrow-terminal regression test was added. Optional standard-library `readline` integration now provides persistent shell history and argparse-derived command/subcommand/option completion on interactive terminals; non-TTY and no-readline environments retain the plain input fallback. History uses the XDG state directory (or `~/.local/state/bettervramd`); the directory is mode 0700 and the history file is created/restricted to mode 0600 before readline reads it. Regression coverage for path selection, fallback, completion candidates, and permission hardening passed in the consolidated 687-test Python run. TTY-aware model-load stage reporting now updates one stderr line on interactive terminals and emits plain stage lines when redirected. Chat separates explicit model-emitted reasoning from the final Assistant answer; Ctrl-C requests cooperative cancellation and returns status 130, while acknowledged cancellation is reported clearly. Regression coverage now targets typed stream separation, TTY/non-TTY lifecycle output, cancellation, and interruption. These tests passed in the consolidated 687-test Python run. RAM cache status/clear now use shared ASCII rendering and support `--json`, matching the other management command groups. The human-readable model list is intentionally limited to name, size, state and default status; detailed registry metadata remains available through `model info` and `--json`. The CLI now supports `model load --estimate` without starting or waking a worker, using the same GPU, context, parallel-slot and thread options as a real load. Existing focused coverage asserts that every override reaches the estimator without loading. New cases additionally assert that the configured default is used when the name is omitted and that `--force --estimate` is rejected before model lookup, estimate, or load/wake. These tests are committed but have not been run. `resource estimate` accepts those same worker options and reports the resolved settings used by the estimate. Run help now explicitly demonstrates the required quoted positional prompt; model load/resource estimate show common option examples, and run/chat document active-then-default model resolution. Focused parser-help regression coverage is authored but not run. New recursive parser-tree coverage asserts that every leaf command exposes --debug, --no-debug, --no-color and --quiet, and checks the model-load estimate and required positional run-prompt guidance. Human-readable `config list` now renders grouped, wrapped setting records instead of a horizontally compressed metadata table; JSON output remains unchanged. Focused regression tests were authored for these additions but have not been run, so this latest slice is implemented but unverified. Chat/run output uses concise channel labels without large separators, and interactive inference suppresses console lifecycle INFO logs while retaining file diagnostics. Leaf commands now accept `--quiet`: it suppresses request/shell banners, model-load lifecycle progress, and console lifecycle logs while preserving file diagnostics, generated answers (with concise Reasoning/Response labels), command results, JSON and stderr errors. Quiet output is newline-terminated. Regression tests cover quiet stream formatting, lifecycle suppression, and parser acceptance. The consolidated Commander validation on 2026-12-07 passed the full Python suite (687 passed in 88.88s), compileall, node --check for app.js and all three browser helper modules, and all 14 Node request-history/streaming/Markdown-renderer tests. CLI smoke checks passed for top-level/model/queue help, plain and JSON version output, and JSON configuration validation. The manager-level all-resources unload path was made explicit (unload_all_models / lifecycle all_models=True) so model unload all no longer relies on the default active-model unload semantics. Interactive shell syntax/command diagnostics now use stderr, recoverable shell command failures affect the eventual process exit status, and Ctrl-C/command cancellation preserves status 130; chat prompt Ctrl-C now also returns 130 (EOF remains a normal exit), with focused regression coverage authored but unrun. Strict JSON serialization now rejects NaN/Infinity, model-load JSON mode suppresses console lifecycle logs and progress, and non-TTY shell and chat sessions omit interactive banners, prompts, and chat-only notices. New regression cases cover strict JSON, full redirected table values, and piped shell output; these additions are authored but have not been run. Interactive terminal/browser acceptance remains pending; no model was loaded or inference run. On 2026-12-07, live hardware acceptance verified default-model `chat` without `-m`, explicit model load/unload, repeated inference, SLEEP/WAKE with worker reuse, and multiple retained sleeping workers. See the Live hardware acceptance section below and ROADMAP.md Priority 1. |
| Plugin catalog and permission configuration | Catalog, API, UI, dormant permission grants and storage hardening implemented; consolidated validation pending; execution unavailable by design | Persistent local descriptor catalog and API; entries default disabled; grants are constrained to a fixed permission allowlist and to permissions requested by each descriptor. The UI can add, enable/disable, grant/revoke, and remove descriptors. Catalog entries are metadata only; API reports `execution_available: false`; no plugin code is imported, installed, or executed. |
| Model registry and default model | Runtime-verified; Register/Load UI separation and backend-derived progress mock-tested | Persistent manifest and independent registration/load. Registration/discovery are metadata-only; explicit Load starts or wakes the managed worker. User ran the focused API/dashboard/lifecycle suite (**199 passed**) and JavaScript syntax check on 6dc47f8. Browser acceptance of load progress remains pending. The registered Qwen3.5 model's persisted BF16 mmproj path was used by the real worker; explicit API unload stopped the process group and released device memory. |
| Model inspection and projector preflight | Implemented | Metadata-only inspection distinguishes definite mismatch from unknown/unverified compatibility. | 
| Dashboard Inspect/Estimate feedback | Browser smoke-tested | Headless Chrome verified Inspect and Estimate actions, progress labels, populated result panels, and API connection without loading model weights. |
| Initial resource estimate | Implemented; conservative | Accounts for weights, supported KV layouts, Qwen3.5 recurrent state, and auxiliary projector file-size headroom. Auxiliary RAM/VRAM headroom is now exposed as a separate estimate component; it is a file-size upper bound, not measured MTMD runtime usage. Runtime overhead remains incomplete. |
| llama.cpp supplementary estimate | Build- and estimate-verified; mock-tested | `llama-fit-params` built from the current custom fork and completed Qwen3.5 + mmproj no-allocation estimates. The Python helper reports main-model and aggregate MTMD/projector totals separately; the dashboard now labels aggregate MTMD rows correctly instead of displaying model-only fields. Zero GPU layers moves projector weights to Host, although the main-model compute estimate still includes CUDA compute memory. |
| Lifecycle and worker pool | Runtime-verified | One awake model at a time; retained sleeping worker reused across text and multimodal requests; explicit unload confirmed process-group exit. |
| SLEEP 2.0 / WAKE orchestration | Runtime-verified for text and multimodal Qwen3.5 paths; quarantine recovery mock-tested | Repeated text and image requests completed after WAKE; MTMD projector reloaded from mmproj; SLEEP returned device-wide VRAM to approximately 45 MiB. Low-budget preflight rejection and recovery passed. Both targeted projector-reconstruction quarantine/cleanup regression tests passed (2 passed); actual llama.cpp MTMD failure injection on hardware remains pending. |
| Private worker IPC | Implemented and runtime-smoke-tested | Inherited AF_UNIX command channel plus independent cancellation channel; protocol v1. |
| CLI multimodal image input | Source implemented | Repeated --image for run; /image for the next interactive chat turn. No audio/video input. |
| HTTP API text streaming | Runtime-verified | Live SSE completion, request-scoped disconnect cancellation, active generation cancellation, and cancellation during Thinking passed against the managed Qwen3.5 worker. |
| Browser text streaming and cancellation | Live streaming verified; UI cancel remains mock-tested | Headless Chrome received real model SSE and observed four incremental answer updates. API-level active cancellation and request-scoped disconnect passed; the dashboard Cancel button itself has not yet been clicked against a live worker. |
| HTTP API image input | Runtime-verified | Synthetic PNG data-URL chat requests returned correct visual descriptions both after fresh model load and after SLEEP 2.0 / WAKE. Image-bearing chat remains non-streaming. |
| Browser image attachments | Browser UI-tested with synthetic transport | Headless Chrome verified PNG selection, preview/removal, mixed text-plus-image ordering, image-only turns, and non-streaming request selection. Live API image inference is verified; live browser file attachment submission remains unverified. Image-bearing history is not restored after page reload. |
| Request queue/history | Runtime-verified; browser pagination mock-tested | New requests are accepted while another inference owns the lifecycle lock. Live queued cancellation left the active request untouched; active and stream cancellation passed; request-history Continue restored the real conversation, model, reasoning, and answer after page reload. |
| Session configuration | Implemented | Allowlisted settings, full config validation, no active worker/model or queued/running requests; not persisted to config file. |
| Model-provided reasoning channel and Thinking toggle | Runtime-verified for the switchable Qwen3.5 template; non-streaming cancellation enhancement implemented; focused regression included in the passing API suite | Live streaming and non-streaming responses returned separate reasoning/final fields; headless Chrome rendered both separately and restored them from request history. Streaming cancellation preserved partial reasoning. The manager now captures internal reasoning deltas for reasoning-capable non-streaming chat so acknowledged cancellation can retain partial output; focused mock regression test is authored but not yet run. Fixed-reasoning and non-reasoning template capability cases remain covered by llama.cpp `test-chat-template`, not a separate live-model run. |
| Audio/video, remote image URLs, tool calls | Not implemented | Deferred. |

## llama.cpp memory/VMM project

| Area | Current status | Evidence / limitation |
| --- | --- | --- |
| Per-buffer CUDA VMM weight allocation | Implemented | Separate from the ordinary CUDA allocator pool; reserves VA and maps physical backing. |
| Pageable-RAM weight backup | Implemented | Logical buffer contents are backed up; mapped physical VRAM backing is released on sleep. |
| Transactional sleep/wake | Implemented; component tests recorded | Prepare/commit/rollback, bounded retry classification, partial-state reconciliation, and cleanup bookkeeping. |
| Orphaned VMM cleanup | Implemented | Failed destruction retains the resource record; later allocations retry cleanup and fail closed while cleanup remains incomplete. |
| Context teardown/recreation | Implemented | Main context and server slot/batch state are rebuilt before reporting awake. |
| Multimodal MTMD sleep/wake | Implemented in source; partial hardware evidence | MTMD state/projector allocations are destroyed on sleep and reloaded from the mmproj file on wake; projector weights are not VMM-backed. |
| Private IPC dispatcher | Implemented and built | Managed worker mode uses inherited descriptors and does not expose a worker TCP listener. |
| Stream events and cancellation | Implemented in protocol | Correlated chunk events share the single-flight command channel; cancellation uses an independent control channel. |
| GGML_CUDA_NO_POOL_VMM | Build- and component-test-verified; runtime allocation validation pending | Isolated CUDA 12.6 / GCC 13 build with `GGML_CUDA_NO_POOL_VMM=ON` and `GGML_CUDA_NO_VMM=OFF`; complete llama-server and three VMM/component test targets built, and `test-model-vmm-transaction`, `test-cuda-vmm`, and `test-cuda-vmm-fault` all passed. Runtime temporary-pool selection and model-weight SLEEP/WAKE behaviour under this configuration remain unmeasured. |
| llama-fit-params MMProj estimate | Build- and estimate-verified; mock-tested | `llama-fit-params` built and completed Qwen3.5 + mmproj no-allocation estimates at 8 and zero GPU layers; all 13 Python estimator tests passed. This does not replace runtime memory accounting. |

## Chat response rendering — implementation and browser acceptance complete

- Added pinned, locally served browser distributions of markdown-it 14.3.1 (MIT) and DOMPurify 3.4.17 (Apache-2.0 / MPL-2.0). The dashboard has no CDN or runtime network dependency for Markdown rendering.
- Added a dedicated renderer module. Raw HTML parsing is disabled, Markdown image syntax is disabled to prevent unsolicited remote image loads, generated markup is sanitized with an explicit element/attribute allowlist, and the sanitized DOM fragment is inserted only after sanitization. If either dependency is unavailable or rendering fails, the assistant output falls back to literal text.
- Assistant completed/restored messages and streamed output now share the renderer. Streaming updates are coalesced with requestAnimationFrame and flushed on completion, cancellation, and interruption. The original Markdown string remains the chat-history/API value.
- User messages and the existing validated image-attachment path remain separate from assistant Markdown rendering.
- Added Node parser fixtures and a standalone browser acceptance fixture covering semantic Markdown, raw HTML, unsafe URLs, remote image suppression, external-link isolation, and stream finalization.
- The user ran the standalone fixture in headless system Chrome on 2026-12-06; all **17 checks passed**. The DOM verified semantic Markdown structures, responsive table wrapper, safe links, raw-HTML neutralization, remote-image suppression, and stream finalization. The renderer remains local-only with literal-text fallback if dependencies or rendering fail.
## API error response contract — implemented; browser offline acceptance pending

- The HTTP API returns stable broad and operation-specific `error.code` values alongside safe `error.message` text. Existing clients that read only `message` remain compatible.
- Explicit request validation remains represented by `ApiRequestError`; expected errors on mutating/lifecycle operations retain their intended 400/403/404/409 mappings.
- Unexpected failures escaping route handlers are logged with the request correlation ID and returned as sanitized 500 responses. Passive status/resource/scheduler/configuration/list snapshots use strict internal-error classification, including `RuntimeError`, so internal faults are not misreported as client conflicts or missing resources.
- Domain-specific codes cover model operations, request submission/cancellation/retry, configuration reads/updates, status/resource/scheduler snapshots, default-model lookup, and inference failures. Queue-worker diagnostics retain a safe message, stable code, and timestamp while detailed exceptions remain in server logs.
- The shared browser formatter supplies titles and recovery guidance for known API codes and classifies network-unavailable, timeout, malformed-response, and interrupted-stream failures. JSON requests, direct streaming requests, SSE parsing, dashboard notices, and Inspect/Estimate feedback use the shared formatter.
- Local validation on 2026-12-06: `tests/test_api_server.py` **121 passed**; `node --test tests/test_streaming.js` **3 passed**; `node --check vramd/web/streaming.js` passed. The API run includes sanitized read-only `RuntimeError` failures, preserved lifecycle-conflict mappings, default-model lookup failures, inference sanitization, and queue diagnostic sanitization.
- Remaining: browser-level offline/server-unavailable acceptance and broader browser verification of recovery guidance across operation panels.

## Latest Monitoring refinement

The dashboard refreshes status, resource telemetry, resource budget, model inventory, queue, request history, and configuration independently. A failed endpoint no longer discards successful responses from the same refresh cycle. Failed sections retain their last known values, the connection indicator distinguishes partial availability, and Monitoring reports stale endpoint names with a manual refresh action. Source regression coverage is committed; browser and automated validation remain pending.

## Verification evidence

### betterVRAMd Python and browser tooling

- On betterVRAMd branch `fix/concurrent-queue-submission`, source baseline `bb2d8bc`: full Python suite **419 passed in 53.78s**.
- Node request-history and SSE parser suites: **11 passed** with `node --test tests/test_request_history.js tests/test_streaming.js`.
- `.venv/bin/python -m compileall -q vramd tests`, `node --check vramd/web/app.js`, `node --check vramd/web/request-history.js`, `node --check vramd/web/streaming.js`, and `git diff --check` passed.
- New queue-admission regression tests verify submission does not block behind the active operation lock, stopped managers reject new submissions, and synchronous `run` claims its own request despite a higher-priority concurrent queue item.
- Headless Chrome 158 exercised the actual dashboard against the live API and Qwen3.5 worker. It observed four incremental answer updates and the exact answer `BROWSER_STREAM_OK`.
- A second live headless Chrome run enabled Thinking and verified separate reasoning/final DOM updates (113 reasoning updates), then reloaded the page and used Continue to restore the original model, user message, reasoning, and final answer.
- The runtime API session used `max_vram_mb=3000` and `memory_reserve_mb=512` for the tested Qwen3.5 + BF16 mmproj placement. This was an in-memory session update only; no config file was changed.
- No persistent dashboard preference/configuration was changed by the acceptance scripts.

### Private IPC and text inference

- Custom CUDA llama-server build succeeded with CUDA 12.6 and compute capability 6.1 at the recorded verification commit.
- The full Python suite passed 161 tests at the earlier IPC integration milestone.
- A Qwen2.5-0.5B-Instruct Q4_K_M smoke test through the actual VRAMDManager exercised structured chat formatting, tokenization, completion, SLEEP 2.0, same-process WAKE, a second completion, another SLEEP, and graceful shutdown.
- The worker PID was retained across sleep/wake. Worker logs confirmed VMM backup/unmap and context reconstruction. After manager shutdown, no worker remained and reported GPU memory returned to 0 MiB.
- This is a controlled text-model smoke test, not a benchmark or stress test.

### VMM and server component tests

- Low-level CUDA VMM and model-transaction tests have recorded passing runs, including fault-injection coverage for allocation, mapping, backup, restore, rollback, and destruction paths.
- The coordinated MTMD lifecycle change compiled; test-server-component passed at the recorded commit.
- Under GGML_CUDA_NO_POOL_VMM=ON and GGML_CUDA_NO_VMM=OFF, the ordinary CUDA allocator source and custom VMM weight source compiled, and test-cuda-vmm-fault linked. Its execution blocked in uninterruptible WSL DXG I/O; no test pass is claimed for that configuration.
- The full llama-server relink with that option and live validation remain pending.

### Supplementary llama.cpp estimate

- Built `llama-fit-params` from custom fork commit `1c6ef85` with CUDA 12.6 / SM 6.1; the full server target was not rebuilt.
- Qwen3.5-4B Q4_K_M + matching BF16 mmproj estimate-only invocation succeeded with 8 GPU layers and with zero GPU layers. The Python estimator consumed both outputs.
- At 8 GPU layers: main model 1,489 MiB CUDA0 + 2,226 MiB Host; MMProj 867 MiB CUDA0 + 24 MiB Host.
- At zero GPU layers: main model weights 2,571 MiB Host, while 1,002 MiB of compute memory remained on CUDA0; MMProj was 867 MiB Host and 0 MiB VRAM. This distinguishes no GPU-resident model weights from the remaining CUDA compute reservation.
- CPU-only MMProj estimation initially exposed a null-device assertion in the fit-params output loop. The fork now maps null/CPU/host-backed entries to Host and aggregates them. `--no-kv-unified` is also accepted by fit-params so the estimate can match the worker's context setting.
- `tests/test_llama_estimator.py`: 13 passed, including CPU-only projector placement and missing projector rows remaining unknown rather than zero.
- These are no-allocation estimates; no server, model tensor weights, or inference were started. Backend initialization can still create a small driver/device context.

### Multimodal hardware acceptance — 2026-12-06

Tested model pair: `Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-Q4_K_M.gguf` plus `mmproj-Qwen3.5-4B-Uncensored-HauhauCS-Aggressive-BF16.gguf`, GTX 1050 4 GiB under WSL2. betterVRAMd source branch `fix/concurrent-queue-submission` at `bb2d8bc`; custom llama.cpp checkout `bettervramd-vmm` at `cab85e9`.

Observed:
- Explicit API unload stopped the retained sleeping worker; manager status became unloaded and `nvidia-smi` reported 0 MiB used.
- A fresh model load then completed image inference and returned `red circle, blue square`.
- The worker automatically completed SLEEP 2.0 after inference. Subsequent requests woke the retained worker, reloaded the matching mmproj, and completed image inference again; observed answers were `red circle, blue square` and `square`.
- Repeated SLEEP 2.0 / WAKE cycles completed without worker exit or quarantine. Worker logs explicitly recorded loading the BF16 mmproj during WAKE.
- With 15 GPU layers, device-wide memory was approximately 2,477 MiB while awake and approximately 45 MiB while retained sleeping. After explicit unload it returned to 0 MiB. These are device-wide samples, not per-allocation measurements.
- The initial/default runtime budget (1,800 MiB max VRAM, 2,048 MiB RAM reserve) rejected the image request with HTTP 409 before worker startup; status remained unloaded and GPU use stayed at 0 MiB. Restoring 3,000 MiB max VRAM and 512 MiB RAM reserve allowed the same image request to succeed. This validates preflight fail-closed behavior and recovery after a budget rejection, not projector reconstruction failure or quarantine.
- The 3,000/512 runtime budget was session-only and was not persisted to config files.

Still pending:
- Controlled insufficient-VRAM projector reconstruction failure, quarantine, and recovery after restoring the budget.
- Separate measurement of projector/MTMD allocation release/reload versus main-model VMM backup/unmap.
- Optional CUDA temporary-pool configuration runtime validation remains a separate Priority 3 task.

The previous 2026-12-05 failure record is superseded for the tested model/build/configuration by these successful fresh-load and post-WAKE image runs; it remains useful historical evidence of the earlier failure mode.

### Chat-first WebUI focused regression validation — 2026-12-06

- `tests/test_dashboard_feedback.py`, `tests/test_model_registry_persistence.py`, and `tests/test_api_server.py`: **137 passed in 50.77s**.
- `node --check vramd/web/app.js` passed with no syntax errors.
- This validates the current dashboard source contracts, model discovery/registry persistence, and API test coverage. It does not prove browser-level navigation state preservation or responsive sidebar behaviour; those remain pending.
- No model was loaded and no GPU inference was run.

### Projector controls and request-history acceptance — 2026-12-06

- Headless system Chrome exercised the real dashboard HTML and JavaScript against a stateful mock API.
- Verified projector association set, clear-to-null, prompt cancellation, and the disabled-state guard for cached mappings/retained workers.
- Verified request history loads 50 initial records and 5 older records, requests offset 50, preserves descending order without duplicates, and hides Load older after the final page. API ordering uses descending `created_at`, then descending `request_id` for timestamp ties.
- Verified mock Load and Unload transitions, including projector controls disabling while loaded and re-enabling after unload. These checks do not validate real worker startup, WAKE, switching, recovery, or inference.
- Targeted dashboard/API/projector Python suite: 104 passed; API-server module: 97 passed; dashboard feedback suite: 4 passed; Node request-history suite: 9 passed. No full-suite rerun on the latest source baseline is claimed.
- No model was loaded, no inference was run, and no GPU operation was performed.

### Thinking capability and reasoning-channel validation — 2026-12-06

- The custom CUDA llama-server at llama.cpp `cab85e9` retained the earlier `test-chat-template` pass for switchable, fixed-reasoning, and non-reasoning templates.
- Live Qwen3.5 Thinking-on streaming returned separate reasoning and final-answer channels; Thinking-off returned ordinary answer content without a reasoning channel.
- Live non-streaming Thinking returned final answer `4` and a separate 446-character reasoning field.
- Headless Chrome against the real API/model rendered reasoning separately from the final answer, observed 113 incremental reasoning updates, and restored both fields after page reload via request-history Continue.
- Cancelling a live Thinking stream after 25 reasoning chunks produced a cancelled request with 82 characters of partial reasoning retained and no final answer; the worker remained alive and sleeping.
- A separate non-streaming queued-request cancellation did not retain partial reasoning. This path does not stream internal deltas to the manager and remains a known limitation distinct from the browser's streaming chat path.

## Local checkout reconciliation

- The queue-admission fix, scheduler request-ID claim, and regression tests were consolidated into the authorized `vmm-sleep-wake` branch by squash merge `84cde6a`. Future implementation continues directly on `vmm-sleep-wake`; no additional working branch is needed.
- The custom llama.cpp checkout remained on `bettervramd-vmm` at `cab85e9`; no llama.cpp source was changed in this task.
- The local `config/default.toml` preference `api.enabled = true` remains a local-only override; the committed default remains `false`. The live memory-budget adjustment was session-only.
- The original pre-sync stash and `/tmp/betterVRAMd-pre-sync-b14ebdd.patch` backup remain preserved. No destructive reset, clean, or rebase was used.

## Current limitations

1. Multimodal image inference after fresh load and repeated SLEEP 2.0 / WAKE is runtime-verified for the tested Qwen3.5 + BF16 mmproj pair. Admission-level insufficient-budget rejection and recovery are verified; source-level projector reconstruction quarantine/cleanup tests are recorded, while real hardware failure injection and phase-separated MTMD memory diagnostics remain pending.
2. Streaming chat cancellation during Thinking is runtime-verified. Non-streaming reasoning-capable chat now captures internal deltas for partial-result retention; focused mock test execution is pending.
3. The supplementary MMProj estimate is build- and estimate-verified; no-allocation output does not replace runtime accounting.
4. The optional ordinary-pool VMM switch needs a complete server relink and CUDA validation after WSL GPU-PV recovery.
5. The Python initial-placement estimate remains conservative and does not fully predict compute/graph/runtime overhead; the tested Qwen3.5 pair required a session-only budget adjustment.
6. Live Thinking and fixed-template component tests pass. A separate live model using a fixed-reasoning (non-switchable) template has not been exercised.
7. Projector controls have mock-browser acceptance and the persisted Qwen3.5 mmproj was used by the real worker. Dashboard-driven projector editing, model switching, and failed-recovery confirmations still need live UI acceptance.
8. The dashboard Cancel button itself remains mock-tested; API-level active and stream cancellation passed against the real worker.
9. Audio/video, remote image URLs, image streaming, and full OpenAI API parity remain out of scope. The Tools/Plugins catalog is implemented as metadata and dormant permission configuration only; executable tools and external connections remain unavailable.


### Shared actionable dashboard error feedback — 2026-12-06

- Local validation of the backend error contract and shared frontend formatter: Node streaming tests **3 passed**; JavaScript syntax checks passed for streaming.js and app.js; tests/test_api_server.py **100 passed in 50.40s**.
- Extended the shared formatter to dashboard notices and model-discovery feedback, including title, original technical message, and recovery guidance. Chat interruption text now uses the same formatted explanation.
- Normalized response-body read failures in both JSON and streaming requests, not only initial fetch() failures.
- Added a dashboard source-contract regression test for shared error feedback. Its execution is pending.
- Browser-level offline/server-unavailable acceptance remains pending. No model was loaded and no inference/GPU operation was performed.


### Domain-specific API error codes — 2026-12-06

- Added a manager-operation wrapper that preserves HTTP status semantics while attaching stable operation-specific codes. It maps expected permission, missing-file, validation, and lifecycle-conflict exceptions to 403/404/400/409; unexpected failures are logged and returned as a safe 500 message with the operation code.
- Applied operation codes to model discovery, registration, lookup, inspection, resource estimation, load/unload, default-model changes, unregistration, projector changes, request submission/cancellation/retry, and session configuration updates.
- Added matching frontend recovery guidance for these codes.
- Added API regression tests for discovery, registration, and model-load failures. Local execution is pending.
- Latest confirmed local checks: dashboard feedback **10 passed**; streaming tests **3 passed**; both frontend JavaScript syntax checks passed; API suite before these domain-code changes **100 passed**.


### Domain-specific API error codes — 2026-12-06

- Added operation-specific API error codes for model discovery/registration/lookup/inspection, resource estimation, load/unload, default-model changes, unregistration, projector changes, request submission/cancellation/retry, and configuration updates.
- The API wrapper preserves expected HTTP status classes (permission 403, missing resource 404, invalid data 400, lifecycle conflict 409); unexpected operation exceptions are logged and returned as a safe 500 message with the operation code.
- Streaming cancellation and inference-failure SSE events now include stable codes; the frontend catalogue provides corresponding recovery guidance.
- Added API regression coverage for discovery, registration, and load errors, and updated SSE cancellation/failure assertions. These latest tests still need local execution.
- Most recent confirmed local tests: dashboard feedback **10 passed**; streaming formatter tests **3 passed**; API baseline **100 passed** before this domain-code slice. No model was loaded or inference/GPU operation performed.


### Operational status and resource-budget error codes — 2026-12-06

- Extended the operation-specific API error contract to manager status, passive resource monitoring, resource-budget calculation, and scheduler status endpoints.
- Added matching frontend recovery guidance and parametrized API regression coverage for all four endpoint failures.
- Local validation of this latest slice is pending. The immediately preceding API/dashboard validation passed 113 tests; streaming formatter tests passed 3 tests.


### Operational snapshot error classification — 2026-12-06

- Reviewed the generic manager-operation exception mapping and identified that read-only status/resource/scheduler endpoints could misreport internal `ValueError`, `TypeError`, or `KeyError` faults as client errors or missing resources.
- These four operational snapshot endpoints now disable that expected-input classification: lifecycle `RuntimeError` remains HTTP 409, while other unexpected snapshot faults are logged and returned as safe HTTP 500 responses with their operation-specific error code.
- Added regression coverage for resource-monitor `ValueError`, resource-budget `KeyError`, scheduler `TypeError`, and manager-status `KeyError`.
- Previous checkpoint on commit `1f27399`: `tests/test_api_server.py` **107 passed**; `node --test tests/test_streaming.js` **3 passed**; syntax checks for `streaming.js` and `app.js` passed. The new strict-classification regression tests have not yet been run locally.


### Queue worker execution diagnostics — 2026-12-06

- Queue-worker exceptions now carry the stable diagnostic code `queue_worker_execution_failed` in the queue-status payload, alongside the existing error text and timestamp.
- The worker clears the code together with the error text/timestamp after a successful scheduler poll, including an empty poll.
- The dashboard now renders the shared title and recovery guidance for this worker error instead of showing only a raw error string.
- Regression assertions cover code publication, locked diagnostic snapshots, and clearing the code after recovery. User validation on 2026-12-06: API suite **111 passed**; Node streaming suite **3 passed**; syntax checks for `streaming.js` and `app.js` passed.
- No worker/model was started by these source changes; validation used API tests and JavaScript checks only.


### API request correlation identifiers — 2026-12-06

- Each API request now receives a correlation identifier. A single caller-supplied `X-Request-ID` is accepted only when it matches the restricted 1–64 character ASCII token format; otherwise the server generates a UUID-style hexadecimal identifier.
- JSON and static responses return the identifier in the `X-Request-ID` response header. JSON error envelopes include `error.request_id`; SSE responses return the header and streaming cancellation/failure events include `request_id`.
- Unhandled JSON and streaming failures include the identifier in server logs. The frontend formatter preserves identifiers from API error envelopes, and dashboard notices display them for support/debugging.
- Added API coverage for caller-supplied IDs, invalid-ID replacement, JSON error propagation, and SSE response headers; Node coverage verifies JSON/SSE error propagation.
- User validation on 2026-12-06: `tests/test_api_server.py` **112 passed** after the request-ID cancellation assertion was corrected. The preceding Node streaming suite passed **3 tests**; `node --check` passed for `streaming.js` and `app.js`; `compileall -q vramd` passed. No model load or inference/GPU activity was required.


### SSE inference error sanitization — 2026-12-06

- Unexpected streaming inference exceptions are logged with the request correlation ID but no longer returned verbatim to the client. The SSE error retains the stable `inference_failed` code and request ID, with a safe instruction to check application logs. Cancellation events also use a fixed safe message rather than forwarding arbitrary exception text.
- The API regression tests verify that internal generation and cancellation exception text is absent from SSE responses, and that event request IDs match their response headers.
- Local validation is pending.


### API read-path diagnostics and non-streaming error sanitization — 2026-12-06

- Added operation-specific error codes for model listing, request-history listing, request lookup, and configuration reads. Passive list/config snapshots classify malformed internal data as HTTP 500; missing request lookup remains HTTP 404.
- Added matching frontend recovery guidance for these read operations.
- Non-streaming chat/text inference now logs unexpected backend exceptions with the request correlation ID and returns a safe `inference_failed` response instead of exposing exception text. Request parsing and validation remain outside this inference wrapper.
- Added API regression coverage for all four read operations and sanitized non-streaming inference failures.
- Local validation is pending; no model load or GPU inference is required.

### Queue-worker API diagnostic sanitization — 2026-12-06

- The queue worker retains the original unexpected exception in private process state and logs its traceback for diagnosis.
- The `/v1/queue` response now replaces that internal exception text with the stable message: `Queue worker encountered an unexpected error. Check the application logs.`
- The operation code (`queue_worker_execution_failed`) and failure timestamp remain available to the dashboard, preserving actionable status without exposing backend paths or exception details.
- The API regression test injects private scheduler/traceback text and verifies it is absent from the response while the diagnostic code and timestamp remain intact.
- Local validation pending.

### API fallback exception sanitization — 2026-12-06

- The HTTP route dispatcher now treats every exception that escapes an explicit `ApiRequestError` or manager-operation wrapper as an internal server failure. It logs the traceback with the request correlation ID and returns only the stable `internal_error` response; raw `ValueError`, `TypeError`, lookup, and runtime exception messages are no longer echoed as client errors.
- Expected request validation remains explicit through `ApiRequestError`, preserving intentional 400/404/405/413/408/501 messages.
- Default-model lookup for queued requests and completion response metadata now uses the manager-operation boundary with `default_model_lookup_failed` and safe 500 handling.
- Regression tests inject private default-model registry details and an unexpected queue snapshot `TypeError`, asserting neither leaks into the API response.
- Local validation pending.

### Streaming default-model lookup sanitization — 2026-12-06

- Streaming chat and text completions now route an omitted-model lookup through the same `default_model_lookup_failed` manager-operation boundary as non-streaming requests.
- A regression test verifies that a private registry exception returns a safe HTTP 500 JSON error before SSE headers are sent, with no inference started and no internal details exposed.
- Local validation pending.

### Read-only API runtime-error classification — 2026-12-06

- Read-only manager operations with `classify_expected_errors=False` now classify unexpected `RuntimeError` exceptions as sanitized HTTP 500 responses, matching the existing treatment of unexpected type, value, permission, and lookup failures.
- Lifecycle and mutating operations retain the existing expected `RuntimeError` to HTTP 409 conflict mapping.
- Added a regression case for a failing manager status snapshot. Local validation pending.


### API error contract validation update — 2026-12-06

- The latest API test run on commit `20a5ed5` passed: **121 passed in 60.28s**.
- This closes the earlier pending local-validation entries for API fallback sanitization, streaming/non-streaming default-model lookup sanitization, read-path domain codes, queue-worker diagnostic sanitization, and strict operational snapshot classification.
- The first run exposed four stale assertions expecting HTTP 409 for unexpected `RuntimeError` failures on passive snapshot endpoints. Those expectations were corrected to HTTP 500 with the safe operation-failure message; the rerun passed all 121 tests.
- Expected `RuntimeError` conflicts on mutating lifecycle operations remain HTTP 409. No model was loaded and no GPU/inference activity was required.


### Non-streaming completion default-model resolution — 2026-12-06

- Non-streaming chat/text completions now resolve an omitted model through the sanitized `default_model_lookup_failed` boundary before calling inference, then use that same resolved model for both execution and response metadata.
- This prevents a completion from running successfully and then returning HTTP 500 because a second, post-inference default-model lookup failed. It also avoids starting inference when the initial default-model lookup fails.
- Added a regression test asserting a failed lookup returns a sanitized 500 and leaves the manager inference call list empty.
- Source and regression test are committed; local API-suite validation passed on 2026-12-06: `tests/test_api_server.py` **122 passed in 60.76s**. No model load or GPU activity was required.


### Non-streaming completion default-model resolution validation — 2026-12-06

- User pulled commit `6294b49` and ran `tests/test_api_server.py`: **122 passed in 60.76s**.
- This validates the regression case proving that a failed default-model lookup returns a sanitized 500 before any inference call, alongside the full API-server test module.
- No model was loaded and no GPU/inference activity was performed.


### Streaming completion default-model reuse — 2026-12-06

- Streaming completions now pass the model resolved before SSE headers are sent into `manager.run()`, rather than passing `None` and triggering a second default-model lookup.
- The streaming completion regression test asserts that the model passed to inference exactly matches the model reported in the first SSE chunk.
- Implementation commit `6b8af3c`; regression assertion commit `46d114a`. User validation passed on 2026-12-06: `tests/test_api_server.py` **122 passed in 61.66s**.
- No model load or GPU activity was required.
- No model load or GPU activity is required for validation.


### Streaming completion default-model reuse validation — 2026-12-06

- User pulled through `daf8c36` and reran `tests/test_api_server.py`: **122 passed in 61.66s**.
- Confirms the resolved default model is reused for streaming inference and response metadata; no second manager-side default lookup is requested by the API.


### Streaming default-model validation guard — 2026-12-06

- Streaming completions now validate the resolved model name as a non-empty string before sending SSE headers, matching the non-streaming path.
- Added regression coverage for both `None` and an empty default-model value; each must return a normal HTTP 400 response without starting inference.
- Implementation commit `4c5be22`; tests commit `ecdd329`. Local API-suite validation is pending.
- No model load or GPU activity is required for validation.


### Streaming default-model validation guard — local validation — 2026-12-06

- User pulled through `97f8c74` and ran `tests/test_api_server.py`: **124 passed in 61.78s**.
- Confirms that streaming completions reject both a missing (`None`) and empty default-model value with a safe HTTP 400 before SSE headers are sent, without starting inference.
- This run also retains coverage for the previously validated API error contract and default-model resolution/reuse paths. No model was loaded and no GPU/inference activity was performed.


### Non-streaming Thinking cancellation — focused local validation — 2026-12-06

- User pulled through `5f44dea` and ran `tests/test_manager_module_lifecycle.py -k cancelled_mid_thinking`: **1 passed, 52 deselected in 0.33s**.
- Confirms that non-streaming reasoning-capable chat retains partial model-emitted reasoning when cancellation occurs before a final answer. The test uses mocked manager/backend components; no model was loaded and no GPU activity occurred.


### Dashboard runtime-settings lifecycle lock — local validation — 2026-12-06

- The Settings form disables runtime configuration edits when the API reports a tracked worker, retained sleeping workers, or cached model mappings, in addition to the existing active-worker/model/queue checks.
- This mirrors `VRAMDManager.update_config()` lifecycle guards and prevents the UI from advertising an edit as available when the backend must reject it.
- User validation on 2026-12-06: `tests/test_dashboard_feedback.py` **11 passed in 0.08s**; `node --check vramd/web/app.js` passed.
- This is source-contract and JavaScript syntax validation; it does not replace browser acceptance. No model was loaded and no GPU/inference activity was performed.

### WebUI feedback requirements — 2026-12-06

- The latest user feedback clarified the intended two-column top-bar structure (Application status/action and Active mode status/action), with Restart Application and conditional Unload controls beneath their respective columns.
- Thinking must remain visible for every model; unsupported models show a disabled control with an explanatory separator/message, while capable models enable it.
- VRAM policy must not impose an arbitrary, non-configurable application reserve. The user must be able to choose the desired headroom policy, including maximum technically feasible VRAM use; hardware, driver, allocator, model, and unavoidable runtime constraints remain real limits.
- Additional WebUI requirements are recorded in Priority 6 of ROADMAP.md: accurate Settings ranges and Apply feedback, distinct Register/Load flows with backend-derived lifecycle progress, persistent Monitoring request details across polling, composer layout/keyboard refinements, safe top-bar restart/unload, and a right-side queue pane reusing the existing scheduler/request APIs.
- These are requirements only. They are not implemented or browser-accepted by this entry. The next step is source-level investigation of configuration validation and the effective GPU placement budget before changing resource policy. No model load or GPU inference was performed.

### VRAM budget source audit — 2026-12-06

- The active default configuration sets `max_vram_mb = 1800`, `minimum_free_vram_mb = 512`, and `runtime_overhead_reserve_mb = 512` on the tested GTX 1050 profile.
- `ResourceBudgetCalculator` computes the GPU budget as `max(0, min(max_vram_mb, free_vram_mb - minimum_free_vram_mb) - runtime_overhead_reserve_mb)`. Therefore, when at least 2,312 MiB is free, the default cap is 1,288 MiB, not the available capacity of a nominal 4 GiB device. The shared runtime-overhead reserve is subtracted from both RAM and VRAM budgets.
- The model estimator then applies a further 1.15 multiplier to estimated weight/KV/recurrent/auxiliary memory. This is an estimate margin, not an actual runtime allocation measurement; the estimator separately warns that compute buffers, graph/workspace and other runtime allocations are not included.
- The manager always obtains the calculated budget before model selection/loading. The current budget calculation does not use `automatic_budget` to bypass or change these caps. The model selector's `auto` policy searches from maximum GPU layers downward; `max` requests full offload and fails if the estimate exceeds the effective budget.
- For the VRAM numeric controls specifically, the current HTML inputs have a lower bound of zero but no hard-coded upper bound; the Pydantic schema likewise validates these fields as non-negative integers. The restrictive behaviour is primarily caused by conservative default budget values and the budget formula, rather than a UI maximum-value validator.
- This is a source audit only. No configuration was changed, no model was loaded, and no GPU/inference operation was performed. Before changing policy, separately validate the intended meaning and independent configurability of the minimum-free reserve, VRAM cap, and runtime-overhead reserve, and retain genuine runtime admission safeguards.



### Model-load terminal progress indicator — implementation — 2026-12-06

- The load-status endpoint marks a successful operation as `status="completed"` and `stage="ready"`, with the message “The model worker is ready.”
- The dashboard was rendering every load-stage message with the shared `.chat-progress` class. Its CSS pseudo-element always animates a spinner, including after the backend had reported the terminal ready state. This was a presentation-state bug, not evidence that the worker was still loading.
- Updated the dashboard to render completed/ready as a static result and failed as a static error; only queued/preparing/starting/loading/waking states retain the processing spinner.
- Commits: `402cfe9` (UI fix), `43db9d4` (source regression test). Local test and browser verification are pending. No model was loaded and no inference/GPU operation was performed.


### Model action feedback scrolling — implementation — 2026-12-06

- Added a shared smooth-scroll helper for visible action feedback.
- Load, inspect, and estimate scroll to the model-details message panel; default/projector/unload/unregister outcomes scroll to the global status notice after the action completes.
- This is viewport navigation, not forced keyboard focus, and does not depend on the current Models layout. It remains applicable when actions move into submenus.
- Commits: `d28d6e4` (UI) and `6461234` (regression test). Local validation and browser acceptance are pending.


### Chat composer refinement — implementation — 2026-12-06

- Moved model selection from the top of the Chat panel into the bottom composer toolbar beside Thinking and Tools.
- Kept Thinking visible for every model. It is enabled only when the selected/default model advertises both reasoning-channel and per-request toggle support; otherwise it is disabled with a concise explanation. Per-model preference persistence is unchanged.
- Enter submits the form; Shift+Enter remains a newline. IME composition is respected so Enter used to confirm composed text does not submit prematurely.
- Expanded the prompt editor height range and retained a flexible input column with a fixed-width Send control. Composer controls wrap on narrow screens.
- Added source regression coverage. Local tests, JavaScript syntax, and browser acceptance are pending; no model load or inference is required.


### Global top-bar lifecycle controls

- Added separate Application and Active mode control columns, retaining API and queue status.
- Added a top-bar Unload action using the existing `POST /v1/models/unload` API. It confirms intent, preserves model registration, is hidden when no model is active, and is disabled while requests are queued/running or another model action is in progress.
- Restart Application is visibly disabled with an explanation. The current process architecture exposes no supervisor/restart contract; browser reload or manager-only restart would not be a truthful application restart and could disrupt active work.
- Focused tests and browser acceptance are pending. No model was loaded, no inference was run, and no GPU operation was performed.


## Queue workspace

**Completed and browser-accepted.** Local validation passed `node --check vramd/web/app.js` and the focused dashboard/API suite (**144 passed**).

- A top-bar Queue control opens a responsive right-side drawer with backdrop, explicit close control, Escape dismissal, and focus return to the opener.
- The drawer consumes the same polled request snapshots as Monitoring and the top-bar queue summary. It displays every queued/running request followed by up to 10 recent terminal requests.
- Cancel, Retry, and Continue use the same renderer and delegated handlers as Monitoring, backed by the existing request lookup, cancellation, and retry endpoints.
- No second queue, duplicate request state, or new backend endpoint was introduced.
- Automated regression coverage was added. No local test execution, browser acceptance, model load, or inference has yet been performed for this change.


### Conversation database foundation — implementation — 2026-12-06

- Added `vramd/db/database.py` and package exports for the SQLite conversation store.
- The initial versioned schema stores stable conversation IDs, titles, timestamps, ordered message records, structured JSON content, optional scheduler request IDs and optional client message idempotency keys.
- Added transactional conversation/message operations, foreign-key cascade deletion, WAL journaling, a 10-second busy timeout, full synchronous commits, and protection against opening a database created by a newer schema version.
- Structured messages reject image URLs and filesystem paths unless represented by managed attachment references. Actual binary attachment management remains a separate next step.
- Added `conversation_database_file` to `VRAMdConfig` and `config/default.toml`, defaulting to `~/.local/share/vramd/conversations.sqlite3`. Documented the path and the separation between database implementation and runtime data.
- Exposed the store through a lazy `VRAMdManager.conversation_database` property, so manager construction and unrelated tests do not create the database until it is used.
- Added `tests/test_conversation_database.py` covering schema creation/versioning, restart persistence, structured content, message ordering, idempotency, request correlation, pagination, rename/delete, validation, and lazy manager ownership.
- Local tests and compile checks have not yet been run. This foundation does not yet include binary attachment file management, conversation API endpoints, or WebUI integration. No model was loaded and no GPU/inference operation was performed.


### Local document Library foundation — implementation — 2026-12-07

- Added a separate lazy-managed Library store under the configurable
  `paths.library_directory`, defaulting to `~/.local/share/vramd/library`.
  It keeps document metadata in SQLite and file bytes in a private local
  directory outside the source checkout.
- The first supported formats are UTF-8 TXT/Markdown and PDF, with a 10 MiB
  per-file limit, extension/MIME agreement, PDF signature validation, generated
  storage IDs, SHA-256 integrity verification, and safe generated storage paths.
- Added authenticated API routes to upload, list, inspect metadata, retrieve
  verified original bytes, and delete Library files. Uploads accept data rather
  than arbitrary server filesystem paths.
- Replaced the Library placeholder with a browser workspace for upload, listing,
  text/Markdown preview, download and deletion.
- Documents remain opaque stored files: no extraction, indexing, embeddings,
  retrieval or automatic inference context is implemented. Those capabilities
  require a later explicit design.
- The browser Library list now pages through the API in batches of 50 rather than
  silently showing only the first 200 documents. The Load more control follows the
  API's total/has-more metadata; manual refresh, upload and deletion restart at page one.
- Added HTTP regression coverage for offset/limit pagination metadata and invalid bounds.
- Batch upload now validates the complete selection before sending any files, then
  attempts each valid file independently. One server/read failure no longer prevents
  later files from uploading; the selection is cleared after the attempt and failed
  filenames are reported so retrying cannot accidentally duplicate successful uploads.
- The user validated the batch-upload change with `tests/test_library.py` (**20 passed in 4.36s**), `compileall`, and `node --check vramd/web/app.js`. A subsequent request-sequence guard prevents stale overlapping refresh/page responses from overwriting newer Library state, blocks duplicate concurrent Load more requests, and keeps the pagination control disabled until all list requests settle; local validation of that follow-up is pending. No model load, inference or GPU operation is involved.


### Configuration inventory default handling — 2026-12-07

- The read-only configuration inventory now includes Pydantic factory-backed
  defaults (for example, the default supported model formats), not only literal
  schema defaults. Filesystem-path defaults are serialized as strings so the
  API response remains JSON-safe.
- API regression assertions cover factory-backed, path and nullable defaults.
  Automated local and browser validation remain pending.


### Advanced configuration inventory fallback — 2026-12-07

- The optional `/v1/config/schema` request no longer participates in the
  dashboard's critical status/resource/model/request refresh.
- If the schema endpoint fails or returns an invalid shape, the advanced
  configuration panel reports that it is unavailable while ordinary dashboard
  and Settings controls continue to render.
- Added a source regression test. Local validation remains pending.


### Persistent conversation submission race guard — 2026-12-07

- Persistent chat turn creation now atomically claims its durable user message
  before scheduler submission. Concurrent requests reusing the same client
  message ID cannot both proceed to inference; the losing request receives
  HTTP 409.
- The claim is replaced by the real scheduler request ID after submission.
  Startup reconciliation can identify a process interrupted before that link
  and persist an interrupted outcome.
- Added SQLite claim/link tests and a concurrent API regression test. An SSE
  disconnect before inference starts now also closes the pending claim with a
  persisted cancelled outcome. Local validation remains pending.


## Persistent configuration

**Implemented; local validation pending.** The configuration loader now supports
a private user-level JSON override file under `~/.config/bettervramd/`
(or `XDG_CONFIG_HOME`). Overrides apply after the base TOML file and before
`VRAMD_*` environment variables. Explicit alternate TOML files remain isolated
from the default user's overrides. `POST /v1/config/persist` validates and
atomically saves user-managed settings with owner-only permissions; it does not
modify `config/default.toml`. The existing `PATCH /v1/config` remains
session-only. Internal identity fields and the hidden API key-file path are
excluded. The advanced Settings panel now exposes a separate persistent-save action
for the current runtime-editable settings, distinct from session Apply.
Focused core/API/UI regression tests passed in the consolidated 687-test Python suite.


### Individual persistent configuration reset — 2026-12-07

- Added `reset_user_config_overrides`, which validates selected field names,
  removes only the requested overrides, preserves all unrelated settings, and
  removes the override file when its final entry is reset.
- The API exposes `POST /v1/config/persist/reset`; the operation does not edit
  the base TOML file or change the current process configuration. It reports
  that a restart is required when an override was actually removed.
- Advanced Settings now offers a **Reset override** action only for fields
  that currently have a saved override, including session-editable settings
  explicitly saved for future launches. The action explains the fallback to
  base TOML values after restart.
- Added core reset, API reset, and dashboard source regression tests.
- **Local validation and browser acceptance pending.** No model load or GPU
  inference is required.


### Permissioned plugin catalog foundation — implementation — 2026-12-07

- Added a persistent local descriptor catalog at
  `~/.config/bettervramd/plugins.json` (or `XDG_CONFIG_HOME`) with atomic
  writes and owner-only file permissions.
- Catalog entries declare an identifier, display name, description, and
  requested permissions. Entries default disabled; grants must be drawn from
  a fixed permission allowlist and remain a subset of the descriptor's request.
- Added authenticated API routes to list, add, update, and remove descriptors.
  Catalog reads explicitly return `execution_available: false`.
- Replaced the Tools/Plugins placeholder with catalog management UI for adding
  descriptors, enabling/disabling entries, reviewing permission requests,
  granting/revoking permissions, and removing entries. The composer Tools menu
  remains an honest non-executable state.
- This does not install/import code, connect to external services, expose
  credentials, or execute tools. Model-initiated tool calls and resource-aware
  orchestration remain unapproved and require a separate design.
- Added unit and API regression tests; they passed in the consolidated 687-test Python suite. No model loading, inference, or GPU operation is involved.



### CLI model unload-all behavior — 2026-12-07

- Added `model unload all` as an explicit CLI alias for the lifecycle
  controller's existing all-resource shutdown path. It stops retained workers
  and releases model mappings without unregistering models.
- Updated command help and added a JSON-mode regression test.
- The focused CLI/lifecycle regression coverage passed in the consolidated 687-test Python suite.


### Manager-level projector persistence integration — 2026-12-07

- Added an end-to-end manager/registry regression using temporary placeholder
  GGUF files. It registers a model, changes its projector through the public
  manager API, constructs a fresh manager against the same registry, and checks
  that the association is restored while the model remains unloaded.
- The test disables GPU monitoring and does not start manager components,
  workers, model loading, or inference. Execution is deferred to the
  consolidated validation session.


### Interactive shell history permissions — 2026-12-07

- The shell now creates a missing history file with mode 0600 and enforces
  private permissions on an existing history file before reading it. The
  containing state directory remains mode 0700.
- Added regression coverage for new and pre-existing history files.
- The regression coverage passed in the consolidated 687-test Python suite.


- Added a lifecycle-level regression confirming the all-resources path stops
  every retained worker, clears all RAM mappings, and leaves model registry
  entries intact. This complements the CLI argument/dispatch test.


### Plugin catalog storage hardening — implementation — 2026-12-07

- The catalog now rejects symlinked storage directories/files and non-regular files on read,
  and rechecks the opened file descriptor before parsing bounded content.
- On POSIX, catalog writes secure the containing directory to mode 0700,
  retain mode 0600 for the catalog file, and fsync the directory after atomic
  replacement for rename durability.
- Added regression coverage for symlinked file/directory rejection and directory permissions.
  Tests and compilation passed in the consolidated validation session. No plugin code is imported or executed, and no external service, model, or GPU is used.


### Interactive CLI configuration and per-load GPU policy — implementation — 2026-12-07

- Added `config list` to show current values, saved-override status, and
  whether each setting is session-editable or restart-required.
- Added `config set NAME VALUE` for validated session-only settings,
  `config set NAME VALUE --persist` for future-launch overrides,
  `config save NAME...` to persist current values, and
  `config reset NAME...` to remove saved overrides.
- Added `model load NAME --gpu auto|off|max|RATIO --context N --threads N`
  for per-worker placement, context and CPU thread settings. Numeric GPU ratios
  are parsed as numbers and validated by the placement selector.
- Context overrides are included in resource estimation and worker launch
  configuration. Retained workers preserve their original GPU policy,
  context and thread settings across inference/wake cycles, and reject
  incompatible context/thread overrides until unloaded.
- Added CLI and lifecycle regression tests; they passed in the consolidated 687-test Python suite, and compileall passed. No GPU or model operations were performed.



### Schema-driven advanced configuration editor — implementation — 2026-12-07

- Replaced the read-only advanced configuration inventory with schema-driven editors for every non-secret, non-internal configuration field.
- Controls are selected from the current JSON-safe value and inventory constraints: booleans use checkboxes, numeric values use number inputs with schema bounds, enum fields use selects, arrays use JSON textareas, and paths/strings use text inputs. gpu_offload accepts its documented keywords or a numeric ratio.
- Each field displays its current value, schema default, constraints/options, and session-editable versus restart-required scope.
- Each field can be independently validated and saved through the existing atomic user-override API; existing overrides can be reset individually. Session Apply remains a separate idle-lifecycle operation and does not silently persist.
- The API key-file path is exposed as ordinary path metadata with safe clear semantics; token contents are never returned or rendered. Internal identity fields remain read-only. No credentials are rendered.
- Added source regression coverage. Python regression coverage, compilation, and JavaScript syntax checks passed in the consolidated validation session. Browser acceptance remains pending; no model or GPU operations were performed.



### Model-switch confirmation accuracy — implementation — 2026-12-07

- Corrected the WebUI model-switch confirmation: the previous active GPU model is normally put to sleep and may remain in the retained worker pool; CPU-only placement, unsafe transitions, or pool/resource policy may instead require worker unload.
- The previous confirmation incorrectly promised a full unload on every switch, contradicting the implemented sleep/retention lifecycle.
- Success feedback now states that the previous model was transitioned out of active use according to lifecycle policy. A source regression test covers the wording against the lifecycle implementation.
- The Python regression passed in the consolidated 687-test suite. Browser acceptance remains pending; no model or GPU operations were performed.



### Persistent Settings inventory synchronization — implementation — 2026-12-07

- Successful per-field save, reset, and Save settings above operations now refresh the configuration inventory and update its in-memory cache, so saved override values and reset state remain visible across later polling refreshes.
- A failed inventory refresh is reported separately from the already-successful persistence operation; it no longer falsely tells the user that a saved override failed. Failed inventory reads remain retryable on subsequent refreshes.
- Added source regression assertions. The source regression passed in the consolidated 687-test Python suite; browser acceptance remains pending.



### API token-file path in Settings — implementation — 2026-12-07

- Exposed the configured API bearer-token file path in the advanced Settings inventory. The path is configuration metadata, not the credential; the token contents remain outside the API configuration response and are never rendered.
- The path can be saved as a validated persistent override or cleared with an empty value. This makes the authentication toggle configurable without requiring manual TOML edits for the path.
- Updated API/schema and persistence regression coverage. The regression coverage passed in the consolidated 687-test Python suite.


### CLI output determinism refinement

Set-valued fields are now serialized in sorted order by the shared CLI output layer, so JSON and human-readable output do not depend on hash iteration order. A focused regression test is committed; execution passed in the consolidated 687-test Python suite.


### Queue CLI help accuracy

Queue command help now documents that request listing spans all lifecycle states and that cancellation supports queued cancellation or cooperative cancellation of a running request. Parser regression coverage passed in the consolidated 687-test Python suite.


### Shared CLI GPU policy validation

Model loading and resource estimation now use the same GPU policy parser and validation rules. Regression coverage checks invalid ratios across both command groups and passed in the consolidated 687-test Python suite.


### CLI model-name resolution — implementation — 2026-12-07

Model loading accepts a unique case-insensitive prefix of a registered model name. Ambiguous prefixes are rejected with the matching registrations listed; unknown names show the available registrations and the `model list` guidance, while an empty registry explains how to register a model. Exact-name precedence and GGUF path loading are preserved. Focused regression tests are committed; execution passed in the consolidated 687-test Python suite.


### Interactive CLI model selection — implementation — 2026-12-07

Ambiguous model prefixes in an interactive terminal now show a numbered list of matching registered models. The user selects one or cancels before any load begins. JSON and non-interactive invocations remain prompt-free and report ambiguity normally. Focused source regression tests are committed; execution passed in the consolidated 687-test Python suite.


### WebUI lifecycle failure feedback — implementation — 2026-12-07

Model load, unload, and retained-worker recovery failures now render operation-specific detail panels containing normalized errors and actionable next steps. Registration-preservation and post-failure worker-state checks are made explicit. Successful unload/recovery clears stale failure details. Source regression coverage is committed; browser validation remains pending.


### CLI queue history readability — implementation — 2026-12-07

Human-readable `queue list` now shows only request ID, model, status, phase, priority, and creation time instead of expanding every scheduler field into a very wide, truncated table. `queue list --json` retains the full request metadata. Regression coverage is committed; execution passed in the consolidated 687-test Python suite.


## Consolidated local validation — 2026-12-07

Desktop Commander validated the current local vmm-sleep-wake checkout. The full Python suite passed 687 tests in 88.88s. Python compileall, git diff --check, JavaScript syntax checks for app.js, request-history.js, streaming.js, and markdown-renderer.js, and all 14 Node helper tests passed. CLI smoke checks passed for root/model/queue help, plain and JSON version output, and JSON config validation.

The validation pass corrected stale regression fixtures/assertions to match current names, typed event callbacks, JSON-mode usage, ASCII alignment, help rendering, and current WebUI helper call sites. It also exposed and fixed a real unload-all semantic gap: omitting a model name continues to unload only the active model, while model unload all now uses an explicit manager/lifecycle all-resources operation. Regression coverage verifies that every retained worker and RAM mapping is released while model registrations remain.

During the code-only test phase, no model was loaded and the GTX 1050 remained at approximately 17 MiB used / 0% utilization. The optional pypdf dependency is absent; PDF parser tests used a controlled test double. The subsequent live default-model lifecycle acceptance is documented below. Live PDF parsing and browser acceptance remain outstanding.


## Live hardware acceptance — 2026-12-07

Desktop Commander completed the first live lifecycle acceptance run on the GTX 1050 using the registered default model qwen2.5-coder-3b-instruct-q4_k_m.

- A one-shot model load invocation reported the worker ready, then correctly stopped it when that CLI manager exited. Sustained lifecycle acceptance was therefore performed in the persistent management shell.
- Persistent-shell loading succeeded with context size 2048 and 19 GPU layers. The worker remained tracked and awake; measured device memory was approximately 1256 MiB.
- The first inference returned the requested exact response OK.
- After inference, betterVRAMd initiated SLEEP 2.0. llama.cpp logs confirmed context release and CUDA VMM weight unmapping completed while the worker process remained alive. Device memory fell to approximately 78 MiB.
- A subsequent inference caused an explicit WAKE transition. Logs confirmed WAKE completed, model/context restoration and successful request completion. Automatic SLEEP completed again afterward.
- model unload all returned Resources Released: Yes. The final manager status showed no active model, no worker, no retained workers, and no cached models. Both model registrations and the selected default remained intact.
- After graceful shell exit, no llama-server process remained and GPU memory returned to the 33 MiB baseline (0% utilization).

The first inference response matched exactly. Two later deliberately constrained prompts produced repeated or truncated text despite successful request completion; treat this as model-output quality/token-budget behavior, not a lifecycle failure. Browser-based acceptance remains outstanding; live optional-pypdf parsing is now verified as recorded in the Non-GPU API and PDF acceptance section.


## Non-GPU API and PDF acceptance — 2026-12-07

Desktop Commander performed an additional non-GPU acceptance pass using an isolated temporary manager configuration (GPU monitoring/offload disabled, temporary database/storage paths, and an ephemeral loopback port). No model worker was started and no GPU workload was run.

- HTTP liveness, status, resources, resource budget, models, queue, paginated requests, configuration, dashboard HTML, and all dashboard JavaScript/CSS assets returned HTTP 200 with non-empty bodies.
- An invalid queue request returned HTTP 400 with the structured API error envelope.
- The served dashboard entry point and `app.js`, `style.css`, `markdown-renderer.js`, `request-history.js`, `chat-context.js`, `streaming.js`, and `composer-editor.bundle.js` assets were fetched successfully. This verifies HTTP serving and asset availability, not interactive browser behavior.
- A focused regression run covering PDF extraction, conversation database/attachments/API, API server, and dashboard feedback passed: **237 passed in 83.39s**.
- The optional `pypdf` 6.21.4 dependency was installed only under `/tmp/bettervramd-pypdf`; the project `.venv` and dependency files were not changed. A generated text PDF was parsed by the real library and returned the expected text. Real encrypted-PDF rejection and malformed-PDF rejection also passed.
- Browser-based interaction remains unverified: Desktop Commander exposes terminal/file operations but no browser-control interface in this session. A user-driven browser pass is still needed for navigation, composer behavior, persisted conversation restoration, attachment picker behavior, and responsive/keyboard accessibility.

The temporary API server was stopped after the checks. No persistent user data, configuration, model registry, or GPU state was changed by this acceptance pass.


## User browser acceptance — 2026-12-07

The user completed a manual browser pass against the isolated GPU-disabled dashboard instance. Navigation/workspace switching, registered-model listing, Library TXT/Markdown upload/preview/download/delete, and Chat image attachment selection/preview/removal all passed. The user reported the overall layout was usable at their normal browser size. No model was loaded, no inference was submitted, and no persistent Settings changes were made. The temporary server was stopped after the check.

Two product-design observations were recorded for follow-up:

- **Chat composer editing:** the composer is currently a native `<textarea>` with Enter-to-submit and Shift+Enter for a newline. `markdown-it` is used to render Markdown in messages; it is not an editing widget and does not provide automatic ordered/unordered list continuation. The user expects editor behavior such as continuing `1. item` as `2. ` on the next line. Treat this as a composer usability enhancement; evaluate a lightweight editor/keyboard enhancement before introducing a large dependency. Preserve plain-text prompt submission, keyboard accessibility, paste behavior, and existing Enter/Shift+Enter semantics deliberately.
- **Tools/Plugins user onboarding:** the current Tools/Plugins view manages declarative catalog descriptors and dormant permission grants only. It does not install or execute code, connect external services, or make tools available to models. The user has not yet defined how end users should discover, register, add, authenticate, or update integrations, nor which integration types should be supported. Keep execution disabled while the manifest, discovery/registration workflow, supported adapter types, credentials, permissions and trust boundaries are designed.


## Settings editor stability — 2026-12-07

The WebUI continues polling live operational data every five seconds. The advanced Settings editor is now rendered only on its initial successful load and explicit configuration save/reset refreshes, rather than being rebuilt on every background poll. This prevents unsaved advanced-setting edits from being discarded by routine monitoring refreshes. A source regression test has been added; it has not yet been run, and browser confirmation is pending.


## Chat reasoning budget and incomplete-turn recovery — 2026-12-08

The first source implementation slice for Priority 0 is implemented and has passed the full non-GPU regression suite (751 Python tests and 36 Node tests). Compile, syntax, CLI, configuration, and diff checks also pass. It has not yet been accepted against the exact local llama.cpp binary/model templates or through live model/GPU inference.

### Reasoning-budget plumbing

- Added inference configuration fields:
  - `reasoning_budget_tokens = 256`: maximum reasoning tokens before the model should transition to its final-answer phase.
  - `reasoning_answer_reserve_tokens = 128`: minimum portion of the request's generation allowance reserved for the final answer.
  - `reasoning_transition_reserve_tokens = 8`: margin for the forced end-marker/transition sequence.
- Both fields are in the Inference configuration group, runtime-editable, and persistable through the existing configuration mechanism.
- Added a pure budget calculation. For each chat request, the effective cap is `min(configured_reasoning_cap, max_tokens - answer_reserve - transition_reserve)`, clamped to zero. The calculation never increases `max_tokens`.
- The scheduler request retains the calculated budget, including through request retry snapshots.
- The manager forwards the budget only for chat requests with a supported reasoning channel and when Thinking is not explicitly disabled.
- The llama.cpp backend includes `reasoning_budget_tokens` in native and multimodal chat-completion payloads.
- The custom llama.cpp fork was inspected on branch `bettervramd-vmm`. Its chat parser derives the actual start/end tags from the active template and only installs the reasoning-budget sampler when end tags are available. This avoids hard-coded `<think>` assumptions, but does not yet provide betterVRAMd with a confirmed per-model “sampler active” capability signal.

### Incomplete-turn recovery

- API handling now recognizes a result with reasoning content but no final answer as incomplete rather than a successful completed answer.
- Persistent conversation content retains the partial reasoning and records `status: incomplete`.
- Streaming and non-streaming Chat responses expose an incomplete marker.
- The WebUI displays an explanatory status, keeps the conversation/composer available, and restores incomplete turns.
- The unanswered user message and incomplete assistant turn remain visible in the transcript but are excluded from the next model prompt, preventing a reasoning-only turn from being replayed as if it were a completed exchange.

### Regression coverage and non-GPU validation

- Reasoning-budget arithmetic, including small `max_tokens` values and zero reasoning budget.
- Manager assignment and answer-reserve behavior.
- llama.cpp native and multimodal request payload forwarding and invalid-value rejection.
- Custom llama.cpp chat-template capability detection for reasoning start/end markers, with positive and negative template fixtures.
- API streaming/non-streaming incomplete markers and persistent incomplete-turn storage.
- Full non-GPU validation: 751 Python tests and 36 Node tests passed; compileall, JavaScript syntax, CLI help, configuration validation, and diff checks passed.

### Remaining work before acceptance

1. Focused same-conversation follow-up, terminal-state context, retry, context trimming, and attachment regression tests are present and pass. Complete full-application browser acceptance of follow-up and reload/restore behavior.
2. Chat now displays the effective configured cap for the current Max tokens value and the answer reserve. The custom fork reports `supports_reasoning_budget` only when the active template yields both start and end markers, and betterVRAMd fails closed when that signal is absent. Verify the signal against the user's local server binary and model templates.
3. Verify that the exact local llama.cpp branch and compiled server binary contain the request-level budget parser/sampler implementation.
4. Verify the supported model templates expose reasoning end tags and that forced transition produces a final answer while staying within the original total `max_tokens`.
5. The new and related non-GPU regression tests pass. Perform full-application browser acceptance next. Reserve model/GPU acceptance for an explicitly authorized idle-GPU session.

Defaults of 256 reasoning tokens, 128 answer-reserve tokens, and an 8-token transition reserve are initial policy values, not model- or hardware-validated optima. See [CHAT_REASONING_BUDGET.md](CHAT_REASONING_BUDGET.md) for the implementation reference and acceptance plan.


## Chat composer editing library evaluation — 2026-12-08

- The attempted custom list-continuation helper was removed. It incorrectly intercepted Enter, which must submit the prompt.
- During evaluation, the native textarea contract was retained until the library integration was packaged: Enter submits; Shift+Enter inserts a newline; IME composition is respected.
- Evaluated OverType from its upstream source. Although it exposes smart-list and explicit list-continuation APIs, its runtime injects a `<style>` element and uses inline style attributes for layout and sizing. Both conflict with the current strict CSP. Do not relax the CSP; OverType is rejected for this application.
- Evaluated `@can3p/headless-mde` 0.0.5. Its MIT-licensed headless entry point operates on a plain textarea, does not import React, and has no runtime dependencies. It provides Markdown list continuation and Tab/Shift+Tab indentation.
- The agreed keyboard contract can be preserved with a small adapter: ordinary Enter is intercepted and submits; Shift+Enter is forwarded as a synthetic ordinary Enter for the library's existing list handler, with a plain-newline fallback when no list rule handles it. IME composition must be left untouched.
- The package is published as ESM source with extensionless relative imports, not a directly usable browser bundle. The user approved a small development-only bundling tool; the implementation below records the resulting pinned esbuild pipeline and committed local asset. No CDN, runtime npm installation, or CSP relaxation.
- This section records the library-selection decision; implementation and validation state is recorded below.

## Chat composer editing — first implementation slice — 2026-12-08

- Added `scripts/frontend/package.json` with exact development pins for `@can3p/headless-mde` 0.0.5 and esbuild 0.28.2. The package is isolated under `scripts/frontend/` so it does not change the Python package or alter Node's module interpretation for existing CommonJS tests.
- Added an esbuild entry point/build script and generated the 16 KB minified local browser bundle at `vramd/web/composer-editor.bundle.js`. The exact npm dependency tree is locked in `scripts/frontend/package-lock.json`.
- Added `vramd/web/composer-editor.mjs`, a small adapter around the library. It intercepts ordinary Enter for form submission, forwards Shift+Enter to the library's existing list handler, and dispatches the newline/input sequence required by the library's production browser path when the library does not prevent the synthetic event. The library remains responsible for list semantics and Tab/Shift+Tab indentation.
- IME composition and keyCode 229 are left untouched. Collapsed-caret Tab/Shift+Tab temporarily selects the current line so the library indents/outdents the whole Markdown item, then restores the caret. Existing text selections are left to the library. The adapter disables unrelated library extensions (link paste, em-dash conversion, ordered-list autocorrection, and custom backspace behavior) to keep the scope narrow.
- The existing app.js Enter-to-submit fallback now ignores the adapter's marked synthetic Enter event, preventing Shift+Enter list continuation from accidentally submitting the form once the bundle is wired.
- Added `tests/test_composer_editor.mjs` coverage for Enter submission, unordered and ordered Shift+Enter list continuation, plain-newline fallback, selected-range replacement, Tab/Shift+Tab indentation, IME handling, and disposal.
- Wired the bundle into `index.html` before `app.js`, added it to the API static-asset allowlist, and kept the strict `script-src 'self'; style-src 'self'` CSP unchanged. The app.js submit fallback ignores the adapter's marked synthetic Enter event.
- Validation performed with Desktop Commander: `npm install` completed; `npm run build:composer` generated the bundle; all 10 `tests/test_composer_editor.mjs` tests passed; `tests/test_api_server.py::test_static_web_assets_are_served_with_security_headers` passed; `python3 -m compileall -q vramd` and `git diff --check` passed. A first targeted API run exposed stale assertions that expected chat-context helper code inside app.js; those assertions were updated to check the extracted helper and its call site.
- Repeatable local browser fixture: from the repository root, run `python3 -m http.server 8765 --bind 127.0.0.1 --directory .`, then launch `/mnt/c/Program Files (x86)/Google/Chrome/Application/chrome.exe --headless --no-sandbox --disable-gpu --screenshot=/mnt/c/Users/HRamo/composer-browser-result.png http://127.0.0.1:8765/tests/browser/composer_editor.html`. The screenshot shows each check and the final pass count. Stop the static server after the check.
- Browser keyboard acceptance was then run in the installed Windows Chrome 158 headless binary via WSL. The reusable `tests/browser/composer_editor.html` harness loads the committed bundle under a strict same-origin CSP meta policy and reports 8/8 passing checks: Enter submission, unordered and ordered Shift+Enter list continuation, plain-newline fallback, Tab indentation, Shift+Tab outdent, IME composition, and selected-text replacement. The harness is a standalone browser fixture rather than a full application visual/accessibility review; full-page styling/accessibility and undo behavior remain for the broader UI acceptance pass. No model load, inference, or GPU operation was performed.

## Consolidated non-GPU validation attempt — 2026-12-08

A consolidated validation run was performed after the composer editor and first reasoning-budget/recovery implementation slices. Results:

- Full Python suite: **713 passed, 37 failed** in 97.42s. The initial collection blocker was a capitalization typo in the new VRAMdManager test import; corrected before the completed run.
- Focused reasoning-budget arithmetic, manager assignment, and incomplete-result tests: **24 passed**.
- Node regression suite: **36 passed**, including chat-context trimming, request-history restoration, streaming, Markdown rendering, and composer adapter coverage. A stale request-history expectation for a reasoning-only cancelled turn was corrected to assert the current incomplete-turn contract.
- Frontend npm ci and npm run build:composer: passed.
- Python compileall, JavaScript syntax checks, CLI help checks, configuration validation, and git diff --check: passed.
- No model was loaded, no inference was run, and no GPU/CUDA operation was performed.

The Python failures are not accepted as harmless. They cluster around test doubles and expectations that no longer match current interfaces/behavior (conversation API fakes missing active/default model lookup, lifecycle estimator mocks missing feasibility results, changed request metadata, and stale dashboard/source assertions), plus a static chat-context asset-serving assertion. These need individual reconciliation and focused reruns before the full suite can be called green. No live model/server compatibility or browser acceptance of the full Chat recovery workflow is claimed. The previously recorded 8/8 headless Chrome composer keyboard acceptance remains valid for its standalone fixture.


## Consolidated validation repair and rerun — 2026-12-08

The earlier 37-failure Python run has been reconciled and the complete non-GPU suite is now green.

- Full Python suite: **750 passed in 94.69s**.
- Node regression suite: **36 passed**.
- Python compileall: passed.
- JavaScript syntax checks for app.js, chat-context.js, request-history.js, and streaming.js: passed.
- CLI root/model help checks: passed.
- Configuration validation: passed.
- `git diff --check`: passed.
- The composer npm dependency install/build and 8/8 standalone Chrome 158 keyboard acceptance remain as recorded in the earlier composer section; they were not repeated during this rerun.
- No model was loaded, no inference was run, and no GPU/CUDA operation was performed.

Corrections made during reconciliation:

- Added `/assets/chat-context.js` to the unauthenticated static GET dispatch set. The file was already in the static asset map, but the dispatch gate returned 404 before it could be served.
- Updated the conversation API test manager double to implement the current `get_inference_model()` contract.
- Completed lifecycle estimator test doubles with explicit feasibility values, including an infeasible result for the retained-worker memory-pressure rejection case.
- Updated retry expectations for the current `reasoning_budget_tokens` request option.
- Updated the reasoning recovery source assertion to inspect `chat-context.js`, where incomplete exchange filtering is implemented, rather than expecting that logic in `app.js`.

The earlier 713-pass/37-failure entry is retained as validation history; it is superseded by this successful rerun. Live llama.cpp/model-template behavior and GPU-backed inference compatibility remain unverified and are not implied by these mock/unit tests.


## Local llama.cpp reasoning-budget integration — 2026-12-08

- The local `~/llama.cpp` checkout was two commits behind `fork/bettervramd-vmm`. The remote already contained the template-level `supports_reasoning_budget` capability implementation and its regression assertions; the local checkout had not yet received them.
- Fast-forwarded the local checkout to `ec3cab9ef7902a0f9dea320bcfec418ba2d317a7` (`fork/bettervramd-vmm`).
- Rebuilt `build-cuda/bin/llama-server` and `test-chat-template` from that commit. The binary reports build 394 / commit `ec3cab9ef`.
- `ctest --test-dir build-cuda -R '^test-chat-template$' --output-on-failure`: **1/1 passed**. The capability regression covers templates with a reasoning channel and both markers, fixed-thinking templates, and plain templates without reasoning support.
- No model was loaded and no GPU/CUDA runtime validation was performed. The next acceptance step is to query the actual loaded model's `/props` capability and verify a natural and budget-forced transition to a final answer.


## Chat transcript copy controls — 2026-12-08

- Removed visible YOU / ASSISTANT labels from transcript bubbles. Each message is now an accessible role="group" with a role-specific accessible name, while existing user/assistant styling and alignment distinguish the speakers visually.
- Added a compact icon-only copy control to each message. Assistant copy text tracks streamed response text and remains disabled until there is content. User message copying preserves typed text and identifies attached Library documents and images without attempting to copy binary attachment data.
- Added a small local message-actions.js helper with Clipboard API support and a document.execCommand("copy") fallback, accessible button naming, disabled-state refresh, and copy error handling. It is served as a same-origin static asset under the existing CSP.
- Added tests/test_message_actions.js coverage for message text extraction, icon/accessibility labels, empty-state disabling, clipboard success/failure, and fallback copying. Added tests/browser/message_actions.html and message_actions.js for real-browser interaction acceptance.
- Validation after this slice: **751 Python tests passed**; all **36 Node regression tests** passed, plus the new message-actions helper test. The static web asset/security-header test and message-actions asset route test pass. Python compileall, JavaScript syntax checks, CLI help, configuration validation, and composer bundle rebuild pass. The Chrome headless invocation in this session returned no DOM output, so browser acceptance is not claimed. No model or GPU was used.


## Chat completion statistics — 2026-12-08

- Completed assistant messages now show end-to-end elapsed time from the user's Send action through the completed API response. This includes request admission/preflight and inference, and is labelled as total elapsed time rather than backend-only generation time.
- Exact completion-token usage and predicted_per_second timing are carried from the custom llama.cpp server. Streaming native chat requests now send stream_options.include_usage=true; the backend reads the final usage/timings chunk. Non-streaming native chat and multimodal requests parse the same metadata, and the legacy completion path retains its server-reported rate.
- InferenceResult now has an optional validated generation_tokens_per_second field. The API exposes it in timings.predicted_per_second for both JSON and SSE completions.
- If token usage or generation rate is absent, the UI explicitly shows “Tokens unavailable” or “Speed unavailable”; it does not estimate tokens from characters or divide by end-to-end time.
- Tests cover streamed usage/timings parsing, non-streaming and multimodal metadata, legacy completion timing, API JSON/SSE propagation, SSE final-payload retention, and invalid rate rejection.
- Validation after this slice: **756 Python tests passed**; all **36 Node regression tests** passed, plus the standalone message-actions helper test. Compileall, JavaScript syntax, CLI/config smoke checks, and composer bundle rebuild pass. No model or GPU was used. Full application browser acceptance remains outstanding.


## Standalone API orderly shutdown

- The WebUI top bar exposes **Close Application**, confirms the action, and calls `POST /v1/app/shutdown`.
- The standalone API entrypoint waits for the shutdown signal. Its `finally` path stops the API and then calls `manager.stop()` even if API teardown raises, ensuring manager-owned workers, mappings, and monitors receive cleanup.
- API teardown closes request admission, stops accepting new connections, drains active handlers (including the shutdown request's response), then stops and joins the queue consumer. A still-running consumer remains owned and prevents an overlapping replacement on restart.
- The shutdown endpoint rejects request options. Focused API tests cover the signal, invalid options, admission closure, stalled-request timeout, and stop/restart synchronization; dashboard source regression coverage checks the button and API action.
- Source review confirms the intended ordering. Full browser acceptance and an end-to-end standalone-service shutdown run remain pending. No tests were run as part of this source review.


## Conversation Edit/Regenerate branching

The user approved non-destructive branching on 2026-12-08. The original conversation remains unchanged; Edit and Regenerate create a separate branch.

Implemented at source level:
- SQLite schema version 4 stores nullable parent/source-message ancestry, a fork-operation idempotency table, and validated per-user-message generation options. Legacy messages without saved options remain supported.
- Both streamed browser chat and non-streamed/API queue turns persist the effective model, max tokens, temperature, top-p, and explicitly supplied Thinking state.
- ConversationDatabase.create_conversation_branch creates the branch and copies its eligible message prefix in one SQLite transaction. New messages receive new IDs and do not inherit scheduler request IDs. Repeated operation IDs return the existing branch and cannot be reused for a different source/action.
- Branch prefix filtering excludes incomplete/unanswered exchanges and retains useful partial text from failed/cancelled/interrupted outcomes.
- Managed images are integrity-checked and staged as independent files; the branch transaction registers new conversation-scoped attachment metadata and rewrites references. Staged files are cleaned if the transaction fails or returns an idempotent duplicate. Validated Library snapshots, including materialized snapshots for legacy messages, are copied without changing the source. Idempotent retries are resolved before touching source files.
- POST /v1/conversations/{id}/branches supports Edit and Regenerate. Regeneration requires a persisted terminal assistant outcome and rejects in-progress or unknown states. The selected prompt is copied with a branch-scoped client message ID; the browser reuses that message through the existing streaming endpoint, preserving cloned image IDs and Library snapshots without duplicate messages. Optional prefix-only mode remains available for other clients.
- The browser exposes Edit on saved user messages and Regenerate on saved assistant responses. Edit restores the original prompt and attachments in the composer; the API merges only replacement text into trusted stored content, clones managed images and retains immutable Library snapshots. Regenerate confirms, branches, restores the selected turn's generation settings and resubmits it. Both reuse the persisted branch prompt through the existing streaming endpoint. If an unsubmitted branch is reopened, its prompt is restored for retry. Conversation history and notices identify the parent relationship.
- Legacy turns without saved generation settings explicitly use current defaults. The original conversation and later messages are never modified.

Regression tests have been authored for schema-v2 migration, database branching, source immutability, prefix filtering, idempotency, API actions, managed-image cloning and failure cleanup, legacy Library snapshot materialization, saved generation settings, and prompt text replacement with trusted attachment preservation. They have not been executed. Remaining acceptance: Python/Node suites, browser interactions and forced cleanup failure checks. No live model or GPU is required for these checks.

## CLI chat local document attachments

- Interactive CLI chat accepts `/file PATH` for TXT, Markdown and text-based PDF files, alongside the existing `/image PATH` command.
- Attached documents are bounded, extracted to text, included with the next user message, and retained in the in-memory conversation history. `/clear` resets both pending attachments and conversation context.
- Limits match the WebUI chat attachment policy: four documents and 128 KiB combined extracted text across the conversation, with a 10 MiB source-file cap and the existing 100-page PDF limit. Scanned/image-only PDFs remain unsupported without OCR.
- Focused CLI regression tests have been added. Tests, syntax checks and terminal acceptance have not been run; validation remains queued for the collective session.

## CLI shell history and model selection hardening

- Interactive shell history now opens history files with `O_NOFOLLOW` where supported, verifies the opened descriptor is a regular file, and enforces mode `0600`. An existing symlink is rejected without changing its target.
- History saves use a private temporary file in the protected state directory and atomic replacement, so a symlink swapped in after startup is replaced rather than followed.
- Model load's unique case-insensitive prefix resolver now returns the canonical registered model name in interactive, non-TTY, and JSON modes, including for case-insensitive exact-name input. Ambiguous prefixes retain the interactive numbered selection and remain prompt-free in JSON/non-TTY use.
- Regression tests cover existing and swapped history symlinks and canonical-name resolution. No tests or builds were run; collective CLI validation remains pending.

## CLI default-model chat acceptance coverage

- Added a focused chat regression ensuring an omitted `-m` remains omitted when calling the manager, allowing the manager to select the active model first and the persisted default second.
- Added chat-help coverage for the local `/file PATH` and `/image PATH` attachment commands and the documented implicit model-selection order.
- This is source-level/mock coverage only. No tests, builds, or live model inference were run; collective validation remains pending.


## CLI cancellation status during shutdown

- Preserved exit status 130 when Ctrl-C interrupts a command or the interactive shell, even if application shutdown subsequently raises an error. The shutdown error is still reported to stderr.
- Applied the same rule to normal one-shot CLI execution and the interactive management shell.
- Added regression coverage for both shutdown paths. Tests and builds were not run; collective validation remains pending.


## Redirected CLI output control-character assertion

- Corrected the redirected-table regression test to reject actual carriage-return and ANSI escape characters rather than literal backslash sequences.
- No runtime behaviour changed. The test remains unrun for collective validation.


## CLI inference argument validation

The `run --predict` and `chat --predict` options now require a strictly positive integer, and `queue cancel` requires a positive request identifier. Invalid zero/negative limits fail during argument parsing rather than reaching inference execution. Model-load and resource-estimate overrides also validate the 512-token minimum context size and positive parallel-slot/thread counts before manager startup. Focused parser regression cases cover inference limits, queue IDs, invalid worker overrides, and accepted minimum boundaries; these additions have not been run and remain queued for collective validation.


## Configuration recovery commands

`config set NAME VALUE --persist` and `config reset NAME...` now run without constructing the application manager. This allows persistent overrides to be repaired or removed even when the current saved configuration prevents normal manager startup. Session-only `config set` continues to use the manager and its runtime validation/worker-safety checks. Focused regression cases assert the persistent paths do not call `run_with_manager`; tests have not been run and remain queued for collective validation.


## Cache clear feedback

`cache clear` now reports an explicit `cleared: true` result together with the post-clear cache status, rather than passing the manager's `None` return value to the output renderer. Help clarifies that the command clears all cached model mappings from RAM. Plain/JSON regression cases are authored but not run; collective validation remains pending.

## 2026-12-08 collective validation repair

The user's full Python suite reported **826 passed, 15 failed**. The failures were traced to a mixture of outdated test expectations/fixtures and one real validation gap: persisted conversation temperature accepted values above the supported maximum. Temperature is now constrained to the finite range 0–2. The CLI entry point now converts argparse help/error exits into integer return codes for in-process callers while preserving the same command-line status. Tests were aligned with the current schema version, non-TTY chat behavior, model-selection interface, WebUI conversation/progress wiring, lifecycle defaults, and shell diagnostics. These changes have not been tested locally; a fresh full-suite run is still required.

## 2026-12-08 — Final two validation fixture corrections

- The next user-run full suite reported 843 passed and 2 failed.
- Updated the config-list test manager to provide the current value for `worker_max_parallel_requests`, which the human-readable renderer correctly displays when present.
- Updated the lifecycle controller fixture so its cache mock returns an empty cached-model inventory by default. This matches the real cache interface used by unload cleanup.
- These are fixture corrections only; production behavior was not changed in this pass.
- No tests, builds, model loads, or GPU operations were run. Awaiting the user's next collective validation run.


## 2026-12-08 — CLI regression suite clean

The user's collective full Python regression run passed: **845 passed in 114.88s**. This includes the latest Priority 3 CLI changes and the final two focused corrections. Python regression coverage is green; this does not replace the remaining real-terminal acceptance for TTY interaction, shell completion/history, command help/error guidance, and piping/redirection. No local tests, builds, model loads, inference, or GPU operations were run by the assistant.


## 2026-12-08 — CLI help audit checkpoint

The user's latest collective full Python regression run passed: **849 passed in 112.46s**. Subsequent help-only changes clarify config persistence/value arguments, cache-clear scope, and run/chat model/token arguments. Focused regression tests for this new slice are committed but await the next collective run. Real-terminal acceptance remains outstanding.


## 2026-12-08 — Shell path completion edge cases

Model-path completion now preserves tilde-prefixed home paths and recognizes positional GGUF paths after model-load options. Focused tests cover these cases and registration's optional projector argument; validation awaits the next collective test run.


## CLI progress visibility and usage clarification

Interactive model-load progress now stands out with a bold bright-cyan marker while retaining the single-line updating behavior. Redirected output stays plain; `--no-color`, `NO_COLOR`, and `TERM=dumb` disable styling. Root usage keeps argparse's correct `vramd [-h] <command> ...` ordering, while subcommand help is invoked after the command. Regression tests were added but have not yet been run.


## Interactive shell help correction

Shell-level `help` now displays prompt syntax (`vramd> <command> ...`). The shell accepts an optional `vramd` prefix and command-first help shorthand (`-h status` becomes `status --help`). Standalone executable usage remains conventional. Focused tests are authored and awaiting collective validation.



## 2026-12-08 — Monitoring request diagnostics

Request detail panels now show the effective scheduler Thinking budget, backend finish reason, prompt/generated-token usage when those fields are supplied, and explicitly label reasoning-only results as incomplete when no final answer exists. Optional fields are omitted when unavailable rather than displayed as zero. Focused source regression coverage has been added; the 859-test full-suite result predates this slice, and browser acceptance remains pending.


## Monitoring token-usage display correction

Request detail usage now formats prompt and generated-token counts independently. If one count is missing, it is shown as unavailable rather than being coerced to zero by the numeric display helper. Focused source regression coverage has been added; validation remains pending.


## Monitoring background-poll announcement refinement

The Monitoring refresh status now announces an in-progress/successful refresh only for an explicit manual refresh. Routine five-second polling updates the visible status only when an error occurs or recovers, and repeated identical errors do not retrigger the live region. This prevents screen-reader announcements from repeating on every successful poll while preserving failure/recovery feedback. Focused source regression coverage has been added; validation remains pending.


## 2026-12-08 — Recover completed chat turns with no answer text

- Completed chat results with an empty or whitespace-only final text are now classified as incomplete even when the model emitted no separate Thinking/reasoning text. This closes a gap where an empty assistant response could be stored as an ordinary completed turn.
- The same classification is applied to synchronous and queued persistence paths. Non-streaming and streaming API completion metadata identify the missing final answer; the Chat notice now distinguishes an empty response from one that ended after Thinking.
- Request-history restoration marks the unanswered user/assistant pair incomplete, and persistent `/turns` context reconstruction excludes it while preserving earlier completed exchanges.
- Added Python API coverage for persistence, response metadata, and same-conversation follow-up, plus Node restoration coverage. Tests and browser checks have not been run; this slice is queued for collective validation.


## 2026-12-08 — Distinguish prompt context overflow from generation limits

- The llama.cpp backend already fails before generation when the system prompt plus latest user message cannot fit after older-turn trimming. The API previously flattened this into a generic inference failure.
- Added a narrow classifier for that explicit backend error. Streaming and non-streaming Chat now return the distinct `context_overflow` code with actionable guidance, and persistent turn outcomes retain the same explanation. Generation that actually starts and ends without a final answer remains an incomplete turn instead.
- Added API coverage for both response modes and persisted failure details, plus shared Chat error-guidance coverage. Tests and live model acceptance have not been run; collective validation remains pending.


## 2026-12-08 — Show empty-answer outcomes in request diagnostics

- Monitoring request details now identify completed chat results with no final answer text as incomplete even when the model emitted no Thinking/reasoning text. The existing reasoning-only wording remains for results that contain Thinking but no answer.
- Added source regression coverage for both diagnostic messages. No tests or browser checks were run; this change is queued for collective validation.

## Conversation history refresh ordering

Conversation-history list refreshes now use a monotonically increasing request sequence. Only the newest response may replace the visible conversation list or report a refresh error, preventing slower overlapping requests from restoring stale history after a newer refresh has completed. A focused source regression test is authored; browser acceptance and the next collective test run remain pending.

## Conversation refresh race protection

Conversation-history list refreshes now reject stale overlapping responses and errors. The post-completion Edit/Regenerate metadata fetch also checks that the active conversation, chat-load sequence, and in-memory history snapshot still match before attaching persisted message IDs or adding actions to the transcript. Focused source regression coverage is authored; browser acceptance and the next collective test run remain pending.

## 2026-12-08 focused dashboard validation

The user-run `tests/test_dashboard_feedback.py` suite passed **43 tests in 0.60s** after correcting the two stale assertions for incomplete-chat classification and unavailable token usage. Two subsequent conversation-refresh race guards and their regression tests have since been added and are not included in that 43-test result; validate them in the next collective run.


## SSE parser line-ending compatibility

The browser stream consumer now handles all EventSource line-ending forms (LF, CRLF and CR), including CRLF split across arbitrary network chunks and the response-text fallback. Focused Node regression tests cover CR-only framing in both paths. Source implementation and tests are committed; validation remains pending.


## SSE completion and framing

The SSE consumer now cancels the response reader immediately after `[DONE]`, so completion does not depend on the server closing the connection. Regression tests cover prompt reader cancellation, actual CR-only separators, CRLF split across chunks, and the response-text fallback. The fixtures were reviewed and corrected to use real CR characters. Validation remains pending.


## Conversation reset and deletion race guards

New Chat now validates all blocking conditions before invalidating an in-progress conversation restore. This preserves the restore if a chat response or attachment read causes the reset to be rejected. Deleting the active conversation is likewise blocked while chat submission, conversation restoration, or attachment reading is active. Source regression tests cover both orderings and await the next collective run. No browser acceptance was performed.
The active-conversation deletion guard also covers an open saved-prompt edit, so the subsequent reset cannot be rejected after the conversation has already been deleted.


## Commander validation update — 2026-12-08

The first collective Commander session exercised the local API, CLI and GTX 1050 runtime. The authoritative step-by-step record is [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).

- Automated checkpoint: **882 Python tests passed**, **43 Node tests passed**, Python compileall passed, CLI root/model/resource help passed, and `config validate` passed. This checkpoint predates the later measured-memory admission patch and must not be used to claim that patch is tested.
- P0 live behavior: the loaded Qwen3.5 worker advertised reasoning-channel, Thinking-toggle and reasoning-budget support. Thinking ON produced a final answer with a 256-token reasoning budget; Thinking OFF produced a final-only answer. A deliberately oversized prompt returned a clear context-overflow error, and a smaller follow-up in the same conversation succeeded. An interrupted streamed turn retained partial output and a same-conversation retry succeeded.
- P1/P2 API acceptance: conversation CRUD, Edit/Regenerate branch creation, payload-bound idempotent retry, image attachment API, API status/resource polling, explicit model load/unload, and retained-worker SLEEP were exercised. A browser runtime was not available to Commander for full WebUI/accessibility acceptance; API success is not browser acceptance.
- P3 CLI acceptance: help, readable config list, JSON estimates, estimate-only no-load behavior, default-model piped chat without `-m`, and API load/unload passed. Shell TTY, completion/history and full cancellation/redirection matrix remain incomplete.
- P4 live multimodal behavior: a fresh Qwen3.5 + matching BF16 mmproj load completed image inference; a second image inference succeeded after manager-controlled SLEEP/WAKE and MTMD reconstruction. Logs showed projector release before main-model VMM unmap. Device-wide VRAM observations were approximately 0 MiB free at peak MTMD initialization, 594 MiB free after projector release, and 3,362 MiB free after main-model VMM unmap. These are device-wide observations, not allocation-level attribution. The worker remained tracked and sleeping.
- P4 admission gap and follow-up: the primary estimator had accepted a full-GPU placement while llama.cpp's no-allocation estimate reported about 4,059 MiB VRAM against about 3,445 MiB allocatable. The source now combines the primary estimate with llama.cpp's measured context/compute/projector footprint, caches measurements, can reduce automatic GPU layers, rejects infeasible explicit placements, and rechecks retained placement on WAKE. **This follow-up implementation and its new regression tests have not yet been run.** P4 remains blocked pending retest and deterministic MTMD failure/quarantine coverage.
- P7 Library: TXT upload/content/delete passed. PDF upload produced the expected optional-dependency-unavailable feedback because `pypdf` is absent from the base environment; real PDF extraction and browser acceptance remain outstanding in this environment.
- Shutdown: Commander stopped returning results during the final graceful API shutdown attempt. No force-kill was issued; the last confirmed state was the Qwen3.5 worker sleeping with approximately 3.36 GiB VRAM free. API process exit was not confirmed.

The local `config/default.toml` modification was preserved throughout. No test result in this entry implies full browser acceptance or completion of all roadmap priorities.


## 2026-12-08 — P4 focused regression checkpoint

The user ran `tests/test_llama_estimator.py` and `tests/test_measured_memory_admission.py`: **18 passed, 1 failed** in 2.38s. The sole failure is `test_wake_rechecks_retained_gpu_layers_with_retained_worker_threads`; the test's `FakeWorker` lacks the `process` attribute accessed by the retained-worker guard in `prepare_model_for_inference()`. This currently indicates an incomplete test double, not a demonstrated production worker failure. Python `compileall -q vramd` completed successfully. No full suite, Node suite or hardware test was run. See the Session 5 entry in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md). P4 remains unvalidated and blocked.


## 2026-12-08 — P4 focused measured-memory admission retest

The Commander retest on `HRamosPC` used branch `vmm-sleep-wake` at code commit `a55b6b9e5ccc4fb4efe1d42a6322521fc7dcd7ae` (local branch and `origin/vmm-sleep-wake` matched). `tests/test_llama_estimator.py` and `tests/test_measured_memory_admission.py` passed: **19 passed in 0.31s**. `.venv/bin/python -m compileall -q vramd` also completed successfully (exit 0). The pre-existing local `config/default.toml` modification was preserved; it changes the configured VRAM budget, automatic-budget setting, minimum-free-VRAM value and API enablement. This is focused regression/compile evidence only. No full suite, live-model admission, GPU, MTMD reconstruction-failure or recovery/quarantine test was run. P4 remains open pending runtime admission validation and the separate deterministic reconstruction-failure/recovery test. See Session 6 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).



## 2026-12-08 — P4 live measured-admission runtime result

Commander Session 7 exercised the measured-admission path on the GTX 1050 with the registered Qwen3.5 4B model and matching BF16 mmproj. The no-allocation helper rejected 33/33 GPU layers at 4059 MiB and automatic admission selected 24/33 layers. The estimate reported 3438 MiB VRAM, including 867 MiB estimated projector VRAM, against 3478.63 MiB allocatable.

The actual model/context/projector load reached worker-ready state, but device-wide VRAM usage at MTMD initialization peaked at 3771.92 MiB used (323.95 MiB free). That is approximately 293.29 MiB above the configured allocatable budget, although it fits physically in the 4096 MiB device. llama.cpp also logged that it could not fit parameters because the 24-layer value was already explicitly set, then continued to load successfully. The one-shot CLI manager subsequently stopped the worker normally; follow-up status showed no worker and GPU usage returned to 66 MiB.

**P4 measured admission is not accepted.** The helper correctly reduced the initial full-GPU placement and the model reached ready, but the estimate did not conservatively predict actual peak device-wide use relative to the configured 512 MiB runtime reserve. This was a live runtime discrepancy, not a test failure or load failure. The user's local `config/default.toml` changes were preserved. No inference request, full suite, compileall, MTMD reconstruction-failure injection, or quarantine/recovery test was performed. See Session 7 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).



## 2026-12-08 — P4 retained-worker SLEEP/WAKE runtime validation

Commander Session 8 used a persistent `.venv/bin/python -m vramd shell --debug` manager on the GTX 1050. The Qwen3.5 4B model with matching BF16 mmproj loaded successfully; betterVRAMd reported the worker running and tracked, with the model awake. A short inference request completed and triggered manager-controlled SLEEP. llama.cpp confirmed MTMD release, context release and CUDA VMM weight unmap while the worker process remained alive; betterVRAMd then reported the retained worker sleeping.

A subsequent inference request woke that same retained worker. llama.cpp logged `wake-after-mtmd-reconstruction` and `WAKE completed: model weights and inference context are ready`; inference timing followed. The worker then completed another manager-controlled SLEEP. Queue status showed 3 completed, 0 failed. Explicit `model unload` reported `Resources Released: Yes`; final status showed both models still registered, no active/tracked worker and no retained models. The shell exited cleanly, no llama-server process remained, and GPU usage returned to 67 MiB used / 3941 MiB free.

**PASS: retained-worker SLEEP/WAKE lifecycle, MTMD reconstruction, inference resumption and clean unload.** This does not resolve or supersede the Session 7 measured-admission discrepancy: actual peak device-wide use still exceeded the configured allocatable budget in that separate test, so conservative admission remains blocked. No failure injection, quarantine test, full suite, or source modification was performed. The user's local `config/default.toml` change was preserved. See Session 8 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).



## 2026-12-08 — P4 deterministic recovery-test checkpoint (Commander Session 9)

The four-test focused recovery checkpoint produced **2 passed, 2 failed**. The startup cleanup-timeout test passed and confirmed the worker retains its process/backend handles and quarantined state when process-group exit cannot be confirmed. The shutdown-failure test passed and confirmed active model identity and mappings are preserved. Both MTMD WAKE failure-injection tests failed before reaching the injected backend failure: their mocked placement result contains `feasible=True` but omits `gpu_layers`, which the current retained-WAKE admission path reads. These two scenarios therefore remain untested; this is a fixture/call-contract mismatch, not evidence of a production recovery failure. No source or fixture changes were made. See Session 9 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).

An idle WSL-side GPU snapshot reported 33 MiB used / 3975 MiB free, 0% utilization, with no compute-process rows. This does not account for Windows DWM or other host-side allocations. The attempted PowerShell invocation was blocked by Commander policy, so no Windows-host VRAM reading was obtained. Host-versus-WSL attribution of the Session 7 discrepancy remains unverified.



## 2026-12-08 — P5 CUDA temporary-pool checkpoint (Commander Session 10)

The llama.cpp `build-cuda` cache confirms `GGML_CUDA=ON`, `GGML_CUDA_NO_POOL_VMM=ON`, and `GGML_CUDA_NO_VMM=OFF`; the built `llama-server` binary timestamp is 2026-12-08 10:08:08 UTC. Both targeted CUDA tests passed: `test-cuda-vmm` (4.02s) and `test-cuda-vmm-fault` (0.63s). Session 8's live betterVRAMd load/inference/SLEEP/WAKE/SLEEP run used this same binary and confirmed model-weight VMM unmap/restore while the retained worker slept and woke. **P5 remains partial** because this session did not directly instrument ordinary temporary allocations to prove their use of the legacy pool under representative inference. No source or build changes were made. See Session 10 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


## 2026-12-08 — P4 deterministic MTMD recovery tests (Commander Session 11)

The two stale test fixtures in `tests/test_sleep_wake_lifecycle.py` were corrected only by adding the retained placement's `gpu_layers=4` field to their mocked estimate results. No production source, configuration, or build files changed. The focused four-test recovery/cleanup group now passes (**4 passed in 3.07s**), including both previously blocked MTMD WAKE failure-injection paths. The recovery case verifies quarantine, worker stop/removal, cache mapping release and replacement-load recovery. The cleanup-failure case verifies the quarantined worker and mapping remain retained and no replacement load starts when process cleanup cannot be confirmed.

A broader run of the complete lifecycle test module reported **38 passed, 4 failed**. Those four failures are separate stale test contracts: two legacy retained-WAKE tests use a registry fixture without `mmproj_path`, one explicit-load fixture omits `config.threads`, and one force-placement assertion expects an outdated mock-call signature. They were not changed because authorization covered only the two MTMD fixtures.

The deterministic MTMD recovery/cleanup checkpoint is now **PASS**. P4 overall remains **PARTIAL / BLOCKED** until the live measured-admission discrepancy from Session 7 is resolved. See Session 11 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


## 2026-12-08 — Full Python regression checkpoint (Commander Session 12)

On branch `vmm-sleep-wake`, starting commit `79bcf6e62afc596c678e9b4f845ab097f3e55c5f`, the full Python suite was run with `.venv/bin/python -m pytest -q --tb=short`: **880 passed, 9 failed in 116.76s**. The pre-existing local `config/default.toml` modification was preserved; no source, test, config, or build files were changed.

The nine failures are:
- One dashboard source-text assertion expecting an outdated exact lifecycle expression.
- One manager retained-worker test whose fake worker has no shutdown configuration; the second request fails during cleanup before WAKE.
- Three multi-model tests with stale worker/config doubles or an outdated mock-call expectation (`threads` / `model_dump()` / thread argument).
- Four lifecycle tests already identified in Session 11: missing `mmproj_path` or `threads` on fixtures, plus an outdated force-placement mock-call assertion.

These are currently test-contract failures and do not by themselves establish production defects. The suite is not green; all nine remain open for separate test-only triage and, where needed, runtime reproduction. No fixtures were changed during this session. The focused deterministic MTMD recovery group remains green at 4/4 from Session 11. P4 overall remains blocked by the live measured-admission peak discrepancy. See Session 12 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


## 2026-12-08 — Full Node regression checkpoint (Commander Session 13)

The full current Node regression set was run on `vmm-sleep-wake` using `node --test tests/test_*.js tests/test_*.mjs`: **43 passed, 0 failed, 0 skipped** in 1180.07 ms. Coverage includes chat-context trimming/incomplete-turn attachment behavior, composer keyboard and IME handling, Markdown rendering, message actions, request-history restoration, and SSE parsing/cancellation/framing/error handling. No source, test, config, or build files changed. The pre-existing local `config/default.toml` modification remains preserved. This closes the current Node regression checkpoint only; full browser/WebUI acceptance remains outstanding. See Session 13 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


## 2026-12-08 — Interactive CLI smoke acceptance (Commander Session 14)

A persistent `.venv/bin/python -m vramd shell --debug` session successfully handled `help`, `version`, `status`, `model list`, and `resource budget`, then exited cleanly. The interactive help showed the `vramd> <command> ...` usage form and available command groups; version returned `0.1.0`; status showed two registered models, the expected default model, no active worker/model, empty queue counters and no last error; model list showed both registrations; resource budget returned live RAM/VRAM readings with the configured 512 MiB runtime reserves. No model was loaded or inference submitted. No source/config/build files changed, and the user's pre-existing config modification was preserved. This passes basic interactive command dispatch and clean exit only; Tab completion/history, cancellation, redirection/piping and explicit shell load/unload remain outstanding. See Session 14 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


## 2026-12-08 — CLI Tab/history acceptance attempt (Commander Session 15)

Tab completion and Up-arrow history could not be validated through Commander's interactive-process input: it submits each input payload as a complete command line rather than forwarding raw terminal key events. Attempts with Tab, `history`, and an Up-arrow escape sequence were consequently parsed as invalid command names. This is a tooling limitation, not evidence that the CLI completion/history implementation is broken. The shell exited cleanly; no model/inference or source/config/build changes. Repeat these checks in a terminal that supports raw key events. See Session 15 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


## 2026-12-08 — CLI help entry points and compile check (Commander Session 16)

All CLI help entry points returned exit code 0 for root and the `status`, `version`, `model`, `resource`, `run`, `chat`, `queue`, `cache`, `config`, and `shell` command groups. `.venv/bin/python -m compileall -q vramd` also passed. Help output was redirected, so this validates successful parser/help execution, not detailed phrase/default correctness. No source/test/config/build files changed and the user's config modification was preserved. See Session 16 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


## 2026-12-08 — Configuration and read-only JSON CLI acceptance (Commander Session 17)

`config validate` returned `Valid: Yes`. `model list --json` returned both registered models with correct default designation and Qwen3.5 BF16 projector/capability metadata; both models remained unloaded with no retained/running workers. `resource budget --json` returned structured RAM/VRAM totals, availability, allocatable budgets, GPU allowance and the configured 512 MiB reserve warnings. Manager-backed read-only commands started and stopped cleanly. No model load/inference or source/config/build changes occurred; the user's existing config modification was preserved. See Session 17 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


## 2026-12-08 — Queue and cache JSON smoke tests (Commander Session 18)

Read-only `queue status --json`, `queue list --json`, and `cache status --json` all passed. Queue reported enabled with zero requests in every state; list returned an empty array; cache reported zero cached models. Each manager-backed command started and stopped cleanly. No destructive queue/cache operation, model load, inference, or source/config/build change occurred. See Session 18 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


## 2026-12-08 — CLI invalid argument rejection (Commander Session 19)

Five invalid inputs were rejected at argparse time with exit code 2 and specific minimum-value guidance: zero token limits for `run` and `chat`, zero queue request ID, zero worker threads, and context size 511 (minimum 512). These cases did not start the manager or reach model/queue operations. No source/test/config/build files changed; the user's existing config modification was preserved. See Session 19 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


## 2026-12-08 — Multimodal estimate-only CLI validation (Commander Session 20)

The Qwen3.5 4B + BF16 mmproj `model load --estimate --gpu auto --json` path completed successfully without loading weights. It selected 24/33 GPU layers and reported 3438 MiB estimated VRAM against 3462.09 MiB available; the llama.cpp no-allocation measurement included 2571 MiB CUDA model/context/compute, 1144 MiB Host model/context/compute, 867 MiB CUDA projector, and 24 MiB Host projector. A subsequent status confirmed the model remained unloaded, with no worker or retained model. This validates estimate-only behavior and measurement integration, not conservative live admission: Session 7's 3771.92 MiB device-wide MTMD peak discrepancy remains open. See Session 20 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


## 2026-12-08 — llama.cpp model VMM transaction test (Commander Session 21)

The custom `~/llama.cpp/build-cuda` CTest tree discovered and ran `test-model-vmm-transaction`: **1/1 passed** (0.02s test time). No source/build changes were made. This supplements the prior CUDA VMM component/fault tests, but does not directly prove ordinary temporary allocations use the legacy pool; P5 remains partial. See Session 21 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


## 2026-12-08 — Consolidated VMM CTest group (Commander Session 22)

The existing `~/llama.cpp/build-cuda` test tree passed all three targeted VMM tests: `test-model-vmm-transaction`, `test-cuda-vmm`, and `test-cuda-vmm-fault` (**3/3 passed in 0.79s**). No source/build changes occurred. This consolidates the component, transaction and fault regression checks but still does not directly prove ordinary temporary allocations use the legacy CUDA pool; P5 remains partial. See Session 22 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


## 2026-12-08 — Explicit full-GPU placement rejection (Commander Session 23)

An estimate-only load request for Qwen3.5 4B with explicit `--gpu max` was rejected before allocation: llama.cpp measured **543.00/3584.00 MiB RAM** and **4059.00/3462.09 MiB VRAM**, exit code 1. Follow-up status confirmed no worker, active model, retained model or last error. This validates fail-closed explicit placement preflight. It does not resolve the automatic 24/33 live MTMD peak discrepancy from Session 7. No source/test/config/build changes occurred. See Session 23 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).


## 2026-12-08 — P4 automatic measured-admission repeatability (Commander Session 24)

The Qwen3.5 4B + BF16 mmproj automatic load completed and reported worker ready; no inference was sent. Pre-load allocatable VRAM was 3444.73 MiB. A 408-record `nvidia-smi` sampler spanning 67.157 seconds observed a maximum 3133 MiB used / minimum 875 MiB free. After readiness, betterVRAMd reported 3221.6 MiB used / 874.4 MiB free, with 362.4 MiB remaining above the 512 MiB reserve. This steady usage was 216.4 MiB below the 3438 MiB no-allocation estimate. The model unloaded with `Resources Released: Yes`; GPU usage returned to 51 MiB used / 3957 MiB free, the shell exited, and no llama-server remained.

This repeat did not reproduce Session 7's 3771.92 MiB device-wide peak, but it does not explain that earlier observation or establish host-versus-WSL attribution. betterVRAMd and `nvidia-smi` used-memory counters differed by about 88.6 MiB at the post-ready point while free-memory readings were nearly identical. P4 measured admission remains partial pending reconciliation of the earlier peak and telemetry sources. No source/test/config/build files changed; the user's config modification was preserved. See Session 24 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).

## 2026-12-08 — Full Python regression suite clean

The user pulled the test-only corrections and ran the complete Python suite locally:

- `.venv/bin/python -m pytest -q`: **889 passed in 111.16s**.
- Focused dashboard feedback, manager module lifecycle, multi-model lifecycle, and SLEEP/WAKE lifecycle group: **175 passed in 1.71s**.
- The full run supersedes Session 12's 880 passed / 9 failed result. The nine failures were stale test assertions/fixtures and were corrected in test files only. No production source, configuration, or build files were changed during that correction pass.
- This confirms the current Python automated regression suite is clean. It does not imply a fresh Node run, browser acceptance, full interactive TTY acceptance, or closure of the separately open P4/P5 hardware validation items. The last separately recorded Node result remains 43/43.

See Session 25 in [COMMANDER_VALIDATION_RUNBOOK.md](COMMANDER_VALIDATION_RUNBOOK.md).