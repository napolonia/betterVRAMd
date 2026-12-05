# Development status

**Snapshot:** 2026-12-05  
**betterVRAMd source baseline reviewed:** c82736d (branch vmm-sleep-wake)
**llama.cpp source baseline reviewed:** 1c6ef85 (branch bettervramd-vmm)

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
| Model registry and default model | Implemented | Persistent manifest; registration is independent of load; optional projector association is persisted. |
| Model inspection and projector preflight | Implemented | Metadata-only inspection distinguishes definite mismatch from unknown/unverified compatibility. | 
| Dashboard Inspect/Estimate feedback | Implemented; mock-tested | In-button progress, inline errors, and result-panel scrolling; static regression test passes. Browser interaction remains unverified. |
| Initial resource estimate | Implemented; conservative | Accounts for weights, supported KV layouts, Qwen3.5 recurrent state, and auxiliary projector file-size headroom. Runtime overhead remains incomplete. |
| llama.cpp supplementary estimate | Build- and estimate-verified; mock-tested | `llama-fit-params` built from the current custom fork and completed Qwen3.5 + mmproj no-allocation estimates. The Python estimator reports main-model and projector totals separately; all 13 estimator tests pass. Zero GPU layers moves projector weights to Host, although the main-model compute estimate still includes CUDA compute memory. |
| Lifecycle and worker pool | Implemented | One awake model at a time; configurable retained sleeping workers; LRU eviction only for confirmed sleeping workers. |
| SLEEP 2.0 / WAKE orchestration | Runtime-verified for text model path | Manager-controlled worker transitions, quarantine, and full-unload recovery. |
| Private worker IPC | Implemented and runtime-smoke-tested | Inherited AF_UNIX command channel plus independent cancellation channel; protocol v1. |
| CLI multimodal image input | Source implemented | Repeated --image for run; /image for the next interactive chat turn. No audio/video input. |
| HTTP API text streaming | Mock-tested | SSE completion/chat responses and cooperative cancellation; request-scoped disconnect regression covers disconnect before request-ID registration. Focused API/media/manager/worker tests and full Python suite pass. |
| Browser text streaming and cancellation | Parser mock-tested; browser validation pending | Incremental SSE parsing, non-streaming fallback, and cancel action. Node parser/history tests pass. Queued/preparing/generating cancellation is implemented; active cancellation uses request-scoped worker control IPC and preserves the worker/model. Live CUDA cancellation and browser acceptance remain unverified. |
| HTTP API image input | Mock-tested | Base64 JPEG/PNG/WebP data URLs only; non-streaming chat path. Focused media/API tests pass. |
| Browser image attachments | Source implemented; browser validation pending | Local files, previews/removal, image-only turns; image-bearing history is not restored after page reload. |
| Request queue/history | Implemented and tested in earlier baseline | Pagination, priority, retry, queued and active cancellation, distinct cancelled outcome, detailed status and bounded history. |
| Session configuration | Implemented | Allowlisted settings, full config validation, no active worker/model or queued/running requests; not persisted to config file. |
| Model-provided thinking/final channel separation and Thinking toggle | Not implemented | Planned: preserve explicit reasoning-channel metadata through worker/API/UI, display it separately from the final answer, and provide a capability-aware per-request Thinking toggle only where the model/template can genuinely switch modes. | 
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
| llama-fit-params MMProj estimate | Source implemented; build/runtime estimate pending | Estimate-only mode prints aggregate projector totals by backend device. |

## Verification evidence

### betterVRAMd Python and browser tooling

- Latest full Python suite: **366 passed** on 2026-12-05, including the SSE/image-input implementation slice.
- Focused API/media/manager/worker IPC/CLI streaming/dashboard suite: **169 passed**.
- Node streaming parser mock tests passed; all **5** Node request-history tests passed.
- Python compileall and Node syntax checks for app.js, streaming.js, and request-history.js passed.
- The end-to-end mock socket regression now verifies that an SSE disconnect before request-ID registration cancels only the request subsequently reported to that stream; the global cancellation path is guarded against.
- These are mock/source validation results. Browser interaction, live CUDA cancellation, image inference, and model/GPU behavior were not exercised.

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

## Local checkout reconciliation

The Commander checkout was safely fast-forwarded on 2026-12-05:

- The branch was first synchronized from `b14ebdd` to `e29911b`, preserving all eight pre-sync local modifications in the named stash and `/tmp/betterVRAMd-pre-sync-b14ebdd.patch`.
- It was subsequently fast-forwarded from `9d59f89` to the current branch head `c82736d2c33074c633098305b3172da571856537`; no reset, clean, merge, or rebase was used.
- The local `config/default.toml` preference `api.enabled = true` remains an uncommitted local-only override; the committed default remains `false`.
- The original stash and patch backup remain untouched.

## Current limitations

1. Multimodal image inference after WAKE is not hardware-accepted.
2. Browser attachment and streaming behavior still needs browser validation.
3. The supplementary MMProj estimate is build- and estimate-verified; the no-allocation output does not replace runtime accounting.
4. The optional ordinary-pool VMM switch needs a complete server relink and CUDA validation after WSL GPU-PV recovery.
5. The Python initial-placement estimate remains conservative and does not fully predict compute/graph/runtime overhead.
6. Model-provided thinking/final channel separation is not implemented; see Priority 6 in ROADMAP.md.
7. Audio/video, remote image URLs, image streaming, tools, and full OpenAI API parity remain out of scope.
