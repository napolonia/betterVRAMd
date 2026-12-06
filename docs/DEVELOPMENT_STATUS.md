# Development status

**Snapshot:** 2026-12-06  
**betterVRAMd source baseline reviewed:** f4ed9bd (branch vmm-sleep-wake)
**llama.cpp source baseline reviewed:** e21f560 (branch bettervramd-vmm; validation record cab85e9)

This document is the current status source. A feature is not considered verified merely because its source exists.

## Status vocabulary

- **Implemented:** source path exists and has been reviewed.
- **Mock-tested:** tests use controlled substitutes; no live backend/model is implied.
- **Build-verified:** the relevant target compiled at the recorded commit/configuration.
- **Runtime-verified:** the actual worker/model path completed under recorded conditions.
- **Partially accepted:** some hardware behavior was observed, but the complete user-visible requirement was not demonstrated.
- **Unverified / pending:** evidence is missing or the latest changes have not been tested.

## betterVRAMd application

| Area | Current status | Evidence / limitation |
| --- | --- | --- |
| Model registry and default model | Implemented | Persistent manifest; registration is independent of load; optional projector association is persisted. Headless Chrome mock acceptance covered load/unload actions, cached-mapping projector guards, and projector-control gating; live lifecycle behavior remains unverified. |
| Model inspection and projector preflight | Implemented | Metadata-only inspection distinguishes definite mismatch from unknown/unverified compatibility. | 
| Dashboard Inspect/Estimate feedback | Browser smoke-tested | Headless Chrome verified Inspect and Estimate actions, progress labels, populated result panels, and API connection without loading model weights. |
| Initial resource estimate | Implemented; conservative | Accounts for weights, supported KV layouts, Qwen3.5 recurrent state, and auxiliary projector file-size headroom. Runtime overhead remains incomplete. |
| llama.cpp supplementary estimate | Build- and estimate-verified; mock-tested | `llama-fit-params` built from the current custom fork and completed Qwen3.5 + mmproj no-allocation estimates. The Python estimator reports main-model and projector totals separately; all 13 estimator tests pass. Zero GPU layers moves projector weights to Host, although the main-model compute estimate still includes CUDA compute memory. |
| Lifecycle and worker pool | Implemented | One awake model at a time; configurable retained sleeping workers; LRU eviction only for confirmed sleeping workers. |
| SLEEP 2.0 / WAKE orchestration | Runtime-verified for text model path | Manager-controlled worker transitions, quarantine, and full-unload recovery. |
| Private worker IPC | Implemented and runtime-smoke-tested | Inherited AF_UNIX command channel plus independent cancellation channel; protocol v1. |
| CLI multimodal image input | Source implemented | Repeated --image for run; /image for the next interactive chat turn. No audio/video input. |
| HTTP API text streaming | Mock-tested | SSE completion/chat responses and cooperative cancellation; request-scoped disconnect regression covers disconnect before request-ID registration. Focused API/media/manager/worker tests and full Python suite pass. |
| Browser text streaming and cancellation | Browser UI-tested with synthetic SSE | Headless Chrome received synthetic SSE chunks, displayed partial output, exposed Cancel, and preserved partial text with a cancelled state after abort. Live backend streaming and worker cancellation remain unverified. |
| HTTP API image input | Mock-tested | Base64 JPEG/PNG/WebP data URLs only; non-streaming chat path. Focused media/API tests pass. |
| Browser image attachments | Browser UI-tested with synthetic transport | Headless Chrome verified PNG selection, preview/removal, mixed text-plus-image ordering, image-only turns, and non-streaming request selection. Live image inference remains unverified; image-bearing history is not restored after page reload. |
| Request queue/history | Implemented; browser pagination mock-tested | Pagination, priority, retry, queued and active cancellation, distinct cancelled outcome, detailed status and bounded history. Headless Chrome verified 50 + 5 record pagination, stable descending `created_at`/`request_id` ordering, no duplicates, and final-page controls against a mock API. Live queue/worker behavior remains separate. |
| Session configuration | Implemented | Allowlisted settings, full config validation, no active worker/model or queued/running requests; not persisted to config file. |
| Model-provided reasoning channel and Thinking toggle | Implemented; automated tests passed; build-verified; browser UI mock-tested | Separate reasoning-channel and real prompt-switch capabilities flow from llama.cpp through per-model cache, manager/backend, SSE, browser rendering, and request history. At the recorded Thinking validation baseline, the full Python suite passed 410 tests and Node request-history/SSE suites passed 11 tests; llama.cpp chat-template capability tests passed for switchable, fixed-mode, and non-reasoning templates. Headless Chrome verified toggle gating, default-off behavior, per-model preference isolation and reload persistence, request propagation, and separate reasoning/final rendering against a mock API. Live model/template behavior remains pending. |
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
| GGML_CUDA_NO_POOL_VMM | Source implemented; full validation pending | Opt-in legacy temporary CUDA pool while retaining custom model-weight VMM. Under the option, production CUDA objects compiled; the fault test built but could not run during WSL DXG failure. |
| llama-fit-params MMProj estimate | Build- and estimate-verified; mock-tested | `llama-fit-params` built and completed Qwen3.5 + mmproj no-allocation estimates at 8 and zero GPU layers; all 13 Python estimator tests passed. This does not replace runtime memory accounting. |

## Verification evidence

### betterVRAMd Python and browser tooling

- Full Python suite: **410 passed** at the 2026-12-06 Thinking validation baseline, before the final projector/pagination changes recorded later that morning. The earlier streaming/image feature-slice run recorded 367 passes on 2026-12-05.
- After the later projector/pagination changes, targeted validation recorded 104 passing dashboard/API/projector tests, 97 passing API-server tests, 4 dashboard-feedback tests, and 9 Node request-history tests. A full-suite rerun on source baseline `f4ed9bd` has not yet been recorded.
- Focused API/media/manager/worker IPC/CLI streaming/dashboard suite: **170 passed** at the Priority 1 browser-validation milestone.
- Node request-history and SSE parser suites: **11 passed** on 2026-12-06. Python compileall and dashboard JavaScript syntax checks passed.
- The end-to-end mock socket regression verifies that an SSE disconnect before request-ID registration cancels only the request subsequently reported to that stream; the global cancellation path is guarded against.
- Headless Chrome 158 loaded the dashboard with API connected, both registered models visible, and all four CSS/JavaScript assets returning HTTP 200. This exposed and verified the fix for the missing `/assets/streaming.js` GET allowlist entry.
- Browser smoke checks verified Inspect/Estimate progress and result panels; image selection, preview/removal, mixed and image-only payload ordering; and synthetic SSE token streaming/cancellation. The chat transport was stubbed for streaming and image submission, so these checks do not imply live model inference.
- No model weights were loaded and no inference or live worker cancellation was performed.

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

### Multimodal hardware acceptance

Tested model pair: Qwen3.5-4B-Uncensored-HauhauCS-Aggressive Q4_K_M plus its matching BF16 mmproj on a GTX 1050 under WSL2.

Observed:
- Preflight included the projector and selected 8 GPU layers.
- GPU use reached approximately 2003 MiB while model/projector allocations were resident.
- The automatic post-inference SLEEP completed; a later sample showed approximately 45 MiB used.
- WAKE completed and reported approximately 2003 MiB again.

Not accepted:
- The first image request returned completion tokens but empty text.
- The post-WAKE image request did not produce a recorded completion; llama-server exited unexpectedly.
- WSL DXG logs showed GPU virtual-address reservation/query errors and subsequent GPU diagnostic calls blocked.
- The VRAM samples were not tightly bracketed around the SLEEP boundary; treat them as indicative hardware evidence, not a precise allocation delta.
- Image inference after WAKE, repeated cycles, and insufficient-VRAM recovery remain unverified.

### Projector controls and request-history acceptance — 2026-12-06

- Headless system Chrome exercised the real dashboard HTML and JavaScript against a stateful mock API.
- Verified projector association set, clear-to-null, prompt cancellation, and the disabled-state guard for cached mappings/retained workers.
- Verified request history loads 50 initial records and 5 older records, requests offset 50, preserves descending order without duplicates, and hides Load older after the final page. API ordering uses descending `created_at`, then descending `request_id` for timestamp ties.
- Verified mock Load and Unload transitions, including projector controls disabling while loaded and re-enabling after unload. These checks do not validate real worker startup, WAKE, switching, recovery, or inference.
- Targeted dashboard/API/projector Python suite: 104 passed; API-server module: 97 passed; dashboard feedback suite: 4 passed; Node request-history suite: 9 passed. No full-suite rerun on the latest source baseline is claimed.
- No model was loaded, no inference was run, and no GPU operation was performed.

### Thinking capability and reasoning-channel validation — 2026-12-06

- Full betterVRAMd Python suite: **410 passed**.
- Node request-history and SSE parser suites: **11 passed**. Python compileall and dashboard JavaScript syntax checks passed.
- The custom CUDA llama-server built successfully from llama.cpp `e21f560` with CUDA 12.6 / SM 6.1; the chat-template test and fixture correction were subsequently committed as `cab85e9`.
- The `test-chat-template` target built and passed. Its capability cases cover a genuinely switchable template, a fixed reasoning-channel template, and a template without reasoning support.
- The synthetic test templates were corrected to render the `reasoning_content` message field; this makes the test exercise the actual parser-discovery contract. No production capability-detection change was needed.
- Headless system Chrome then exercised the real dashboard scripts against a mock API: switchable/fixed/non-reasoning toggle gating, per-model preference isolation, localStorage persistence across reload, `thinking: true` request propagation, and separate reasoning/final rendering all passed. No model-load API call was made.
- Browser validation used a mock chat response; no model was loaded, no real inference or live worker cancellation was performed, and no GPU behavior was tested.

## Local checkout reconciliation

- The latest recorded Commander validation includes betterVRAMd implementation commits through `f4ed9bd` on `vmm-sleep-wake` and the custom llama.cpp reasoning-capability implementation at source baseline `e21f560` (validation/documentation commit `cab85e9`).
- The local `config/default.toml` preference `api.enabled = true` remains a local-only override; the committed default remains `false`.
- The original pre-sync stash and `/tmp/betterVRAMd-pre-sync-b14ebdd.patch` backup remain preserved. No destructive reset, clean, or rebase was used.

## Current limitations

1. Multimodal image inference after WAKE is not hardware-accepted; repeated cycles and insufficient-VRAM projector recovery remain unverified.
2. Live backend text streaming, active worker cancellation, and live image inference remain unverified. Browser transport/controls have mock acceptance only.
3. The supplementary MMProj estimate is build- and estimate-verified; no-allocation output does not replace runtime accounting.
4. The optional ordinary-pool VMM switch needs a complete server relink and CUDA validation after WSL GPU-PV recovery.
5. The Python initial-placement estimate remains conservative and does not fully predict compute/graph/runtime overhead.
6. Thinking automated tests, custom llama-server build, and headless browser preference acceptance pass. Actual model/template prompt switching, live reasoning output, streaming/history restoration, and cancellation mid-thinking remain pending.
7. Projector UI and request-history pagination have mock-browser acceptance; real mmproj association compatibility and real wake/switch/recover lifecycle labels still need validation.
8. Audio/video, remote image URLs, image streaming, tools, and full OpenAI API parity remain out of scope.
