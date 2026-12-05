# Development status

**Snapshot:** 2026-12-05  
**betterVRAMd source baseline reviewed:** 43b9628 (branch vmm-sleep-wake)
**llama.cpp source baseline reviewed:** bbf374e (branch bettervramd-vmm)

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
| Initial resource estimate | Implemented; conservative | Accounts for weights, supported KV layouts, Qwen3.5 recurrent state, and auxiliary projector file-size headroom. Runtime overhead remains incomplete. |
| llama.cpp supplementary estimate | Source implemented; validation pending | llama-fit-params estimate-only path reports main-model rows and aggregate MMProj totals. Focused mock tests and current build/invocation remain pending. |
| Lifecycle and worker pool | Implemented | One awake model at a time; configurable retained sleeping workers; LRU eviction only for confirmed sleeping workers. |
| SLEEP 2.0 / WAKE orchestration | Runtime-verified for text model path | Manager-controlled worker transitions, quarantine, and full-unload recovery. |
| Private worker IPC | Implemented and runtime-smoke-tested | Inherited AF_UNIX command channel plus independent cancellation channel; protocol v1. |
| CLI multimodal image input | Source implemented | Repeated --image for run; /image for the next interactive chat turn. No audio/video input. |
| HTTP API text streaming | Source implemented; latest feature tests pending | SSE completion/chat responses and cooperative cancellation. |
| Browser text streaming | Source implemented; browser validation pending | Incremental SSE parsing, non-streaming fallback, and cancel action. |
| HTTP API image input | Source implemented; mock tests pending | Base64 JPEG/PNG/WebP data URLs only; non-streaming chat path. |
| Browser image attachments | Source implemented; browser validation pending | Local files, previews/removal, image-only turns; image-bearing history is not restored after page reload. |
| Request queue/history | Implemented and tested in earlier baseline | Pagination, priority, retry, cancellation, detailed status and bounded history. |
| Session configuration | Implemented | Allowlisted settings, full config validation, no active worker/model or queued/running requests; not persisted to config file. |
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

- Last recorded full Python suite: **336 passed** at the documented verification baseline before the later SSE/image-input implementation slice.
- The same baseline recorded 5 passing Node request-history tests, Python compileall, dashboard JavaScript syntax checks, and git diff checks.
- SSE API tests, SSE parser tests, image API tests, and latest browser attachment behavior were added after that baseline. Their execution is not recorded; do not treat them as passed.
- The later image-input implementation recorded mock tests authored but not run. Browser validation was also not performed.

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

The Commander checkout was inspected read-only on 2026-12-05:

- Local branch: `vmm-sleep-wake`, HEAD `b14ebddeb0c72a64d2badd6f92868af4f79d1760`.
- Reviewed GitHub source baseline: `43b9628ffa296a298295cb500b05de9cc9fb57dc`.
- Local working tree has uncommitted changes in `PROJECT_DEV.txt`, `PROJECT_ROADMAP.txt`, `PROJECT_MEMORY_FUTURE.txt`, `config/default.toml`, `vramd/core/lifecycle.py`, `vramd/web/app.js`, `vramd/web/index.html`, and `vramd/worker/process.py`.
- Local-only changes include dashboard Inspect/Estimate feedback, model/projector visibility and lifecycle-action clarity, model/mmproj launch logging, and `api.enabled = true` in the local TOML.
- These local changes are not represented by the reviewed GitHub source baseline. They were not overwritten, reset, committed, or tested during this documentation pass.
- The remote branch has now archived all seven root-level `PROJECT_*.txt` files under `docs/legacy/` and removed their root-level copies. The three locally modified legacy documents remain in the Commander working tree because it has not yet been synchronized; their unique additions are represented in canonical docs. Preserve them until a safe branch sync reconciles the remote deletions.

## Current limitations

1. Multimodal image inference after WAKE is not hardware-accepted.
2. The latest SSE and image-input implementation has not received its own recorded test pass.
3. Browser attachment and streaming behavior still needs browser validation.
4. The supplementary MMProj estimate needs mock/build/estimate-only validation.
5. The optional ordinary-pool VMM switch needs a complete server relink and CUDA validation after WSL GPU-PV recovery.
6. The Python initial-placement estimate remains conservative and does not fully predict compute/graph/runtime overhead.
7. Audio/video, remote image URLs, image streaming, tools, and full OpenAI API parity remain out of scope.
