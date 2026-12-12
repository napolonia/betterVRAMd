# P4 VRAM audit — working investigation notes

> Temporary handoff / investigation ledger. This file exists to prevent repeated source audits across P4 sessions. It is not a permanent architecture or status document. Promote durable conclusions into `ROADMAP.md` and `DEVELOPMENT_STATUS.md`, then delete this file when P4 is closed.

**Repositories / refs**
- betterVRAMd: `napolonia/betterVRAMd`, branch `vmm-sleep-wake`
- llama.cpp fork: `napolonia/llama.cpp`, branch `bettervramd-vmm`
- Hardware under test: NVIDIA GTX 1050, 4 GiB, Pascal / SM 6.1, under WSL.
- Current date of this ledger: 2026-12-12.

**Matching llama.cpp source revision rechecked:** branch `bettervramd-vmm` points to `eb8aa951d36f92e96a35959eb912ff96b0f4d62e`. Findings below are against that exact revision.

## 1. P4 objective and acceptance boundary

P4 is to make measured VRAM admission and runtime accounting credible for text and multimodal workloads, including the matching MTMD projector. It is **not accepted** yet.

Hard constraints:
- Preserve the configured **512 MiB runtime free-VRAM reserve**. Do not reduce it, bypass it, or change admission policy to make a test pass.
- Do not adjust local `config/default.toml` or session budgets without explicit user approval.
- Do not launch a model, run inference, build llama.cpp, or perform GPU diagnostics without an explicit user-approved validation window. Source inspection and documentation work are safe to continue.
- Distinguish model-weight VMM from CUDA temporary-pool allocation. `GGML_CUDA_NO_POOL_VMM` and `GGML_CUDA_NO_VMM` are different switches.
- Do not infer allocator use/non-use solely from missing pool-stat output.

## 2. Live evidence already collected (do not repeat without a reason)

The live Qwen3.5 4B + matching BF16 mmproj run:
- Loaded at automatic placement of **22/33 GPU layers**.
- Completed multimodal image inference after manager-controlled SLEEP/WAKE and MTMD projector reconstruction.
- Returned to sleep and unloaded cleanly.
- Device-wide CUDA phase telemetry reached **3683.92 MiB used / 411.95 MiB free**, crossing the 512 MiB reserve by **100.05 MiB**.
- The external one-second NVML sampler reported a materially lower peak (approximately **3082 MiB used / 926 MiB free**).
- An earlier CUDA peak of **3771.92 MiB used / 323.95 MiB free** was also recorded and remains unexplained.
- Two exact-text smoke requests returned `.` instead of expected `OK`, despite scheduler/backend completion. This is a separate correctness symptom that must not be conflated with VRAM accounting.

P4 therefore remains blocked on repeatable, trustworthy measured admission and the unexplained telemetry discrepancy. The successful multimodal inference proves the lifecycle path, not reserve compliance.

## 3. Prior source investigation already completed

### 3.1 llama_context / fit-estimator accounting

Earlier source audit examined the llama.cpp context reservation path:
- `llama_context::output_reserve()`
- `model.create_memory()`
- `sched_reserve()`

Findings:
- Ordinary completion uses defaults **n_batch=2048** and **n_ubatch=512** in both the worker and the no-allocation fit helper.
- Optional layer-input and next-token device buffers are disabled in the ordinary completion context.
- The context output buffer is host-backed, not ordinary VRAM.
- Main active VRAM categories identified were model-weight VMM mappings, KV/recurrent context state, scheduler compute buffers, and MTMD projector weights/shared compute buffers.
- The fit estimator uses a **1.15×** multiplier over its represented weights/KV/recurrent/auxiliary GGUF requirements. It does not fully represent runtime compute-buffer, CUDA graph, workspace, allocator-retention, and driver/library overhead. Treat estimates as estimates, not measured allocations.
- MTMD projector allocations must be accounted for separately from main-model weights. The projector is reconstructed from its configured file on WAKE and is not preserved by model-weight VMM.

These paths and categories have already been reviewed. Re-open them only to answer a specific new question or verify a changed source revision.

### 3.2 CUDA temporary pool behavior

With the recorded build configuration `GGML_CUDA_NO_POOL_VMM=ON`, ordinary CUDA temporary allocations use `ggml_cuda_pool_leg`; model-weight VMM remains enabled because `GGML_CUDA_NO_VMM=OFF`.

Previously established allocator behavior:
- Fresh temporary-pool allocations request **105%** of requested bytes, rounded to a 256-byte boundary.
- Freed blocks can remain cached for reuse; the legacy pool cache is bounded to **256 entries**.
- The llama_context memory breakdown reports active scheduler buffer sizes. It does not directly expose temporary-pool allocation look-ahead or retained cached capacity.
- This is a plausible contributor to an accounting gap, **not a proven explanation** for the 100.05 MiB reserve breach or the larger NVML/CUDA discrepancy.

P5 separately passed at compiled source-path and representative runtime level:
- Build used Release, CUDA 12.6, SM 6.1, `GGML_CUDA_NO_POOL_VMM=ON`, `GGML_CUDA_NO_VMM=OFF`.
- The three targeted VMM CTests passed 3/3: `test-model-vmm-transaction`, `test-cuda-vmm`, `test-cuda-vmm-fault`.
- Do not reopen P5 unless a new source/runtime observation specifically requires it.

### 3.3 Instrumentation already added and attempted

Matching llama.cpp fork commits:
- `c65489de1b82a4035b04d75f58cbac4c739895e9`: opt-in `GGML_CUDA_POOL_STATS=1` counters for the legacy CUDA temporary pool (requested/fresh/reused/retained accounting).
- `eb8aa951d36f92e96a35959eb912ff96b0f4d62e`: synchronize active llama contexts before timestamped CUDA/backend phase samples and add a first-successful-MTMD-encode sample.

Runtime attempt already performed:
- `GGML_CUDA_POOL_STATS=1` was set and inherited by the worker.
- The loaded library contained the instrumentation.
- The worker's mapped library matched the built library on disk.
- A real text inference was attempted.
- **No pool-stat lines appeared.**

This was not enough to conclude that no temporary-pool allocations occurred. Do not repeat this same environment-variable run unchanged.

## 4. New source audit findings (2026-12-12)

The following was inspected in `napolonia/llama.cpp` branch `bettervramd-vmm`:

### 4.1 The pool stats are not device-wide allocation telemetry

- `ggml_cuda_pool_leg::log_stats()` reports only allocations, reuse, and frees that pass through that particular pool object.
- `new_pool_for_device()` selects among the debug pool (`GGML_CUDA_POOL_DEBUG`), the temporary VMM pool when compiled/enabled, and the legacy pool.
- The recorded `GGML_CUDA_NO_POOL_VMM` build flag excludes the temporary VMM-pool branch. It does **not** disable the separate model-weight VMM buffer type.
- Therefore direct CUDA backend allocations, model-weight VMM mappings, cuBLAS workspaces, and CUDA/driver internals are outside legacy pool stats.

### 4.2 Direct allocations outside temporary-pool stats

- `ggml_backend_cuda_buffer_type_alloc_buffer()` routes ordinary CUDA backend buffer allocation through `ggml_cuda_device_malloc()`, except when the separate VMM buffer type is selected.
- `ggml_backend_cuda_context::cublas_handle()` allocates its cuBLAS workspace directly with `cudaMalloc` and registers it using `cublasSetWorkspace`.
- On the recorded GTX 1050 / Pascal configuration, the configured cuBLAS workspace size is **4 MiB per initialized stream handle**.
- Pinned host allocations use `cudaMallocHost`; these are host memory and must not be counted as device VRAM.

### 4.3 Temporary-pool use still expected in quantized matmul

- Quantized MMVQ and MMQ code paths explicitly allocate temporary activation/quantization scratch with `ggml_cuda_pool_alloc`.
- The MMVQ path includes a pooled Q8_1 scratch allocation.
- `ggml_cuda_should_use_mmvq()` allows small batches up to `MMVQ_MAX_BATCH_SIZE` (8), subject to type/architecture-specific thresholds.
- Therefore the direct-allocation findings explain why pool statistics cannot account for total device usage, but do **not** explain why no pool-stat lines appeared during the earlier quantized-model inference.

### 4.4 Continued source findings (2026-12-12)

- Rechecked the fork branch: `bettervramd-vmm` points to `eb8aa951d36f92e96a35959eb912ff96b0f4d62e`, the recorded phase-synchronization instrumentation commit. The inspected files and conclusions below are against this exact SHA.
- `ggml_cuda_pool_leg::log_stats()` is called synchronously on fresh allocations, reuse, and frees. It is not dependent on pool destruction. The only destructor-adjacent event is `cache-flush`, and that is emitted only if cached bytes are actually flushed. Therefore a missing shutdown event cannot explain the absence of all earlier pool-stat lines if this legacy pool was used.
- `GGML_CUDA_POOL_STATS` is read into a function-local static the first time `log_stats()` is called. It must be set before the first logged pool event. The previous run recorded that it was inherited by the worker; no evidence indicates it was changed late.
- `GGML_CUDA_POOL_DEBUG` is also read once. If true, `new_pool_for_device()` selects `ggml_cuda_pool_debug` before considering the temporary VMM pool or legacy pool. The debug pool calls direct `cudaMalloc`/`cudaFree` and has no pool stats.
- betterVRAMd's `vramd/worker/process.py` constructs the worker environment using `os.environ.copy()` and then adds worker-specific `VRAMD_*` values. Thus `GGML_CUDA_POOL_DEBUG` propagates from the API process if it was set there. The previous API/worker value is not recorded.
- The recorded build configuration `GGML_CUDA_NO_POOL_VMM=ON` excludes the temporary VMM pool branch; it does not disable model-weight VMM. Consequently, for that build, the temporary pool selector distinction is debug pool versus legacy pool.
- On SM 6.1, the NVIDIA MMQ-few route is unavailable because its implementation requires Ampere MMA. For supported quantized small-batch matmuls, `ggml_cuda_mul_mat()` checks MMVQ after early cuBLAS fallback guards and MMVQ can allocate Q8_1 scratch through `ggml_cuda_pool_alloc`. The dispatcher can still select cuBLAS for unsupported src1/dst types, unsafe padding/view cases, or when MMVQ/MMQ predicates do not match. Exact route in the prior Qwen run is not recoverable from static source alone.
- The current source's pool stats provide pool-local event/capacity totals only. They do not account for direct backend allocations, model-weight VMM mappings, cuBLAS workspaces, or driver/library allocations.

### 4.5 Exact loaded build metadata: limitation

The GitHub branch confirms source revision, not the exact runtime binary or its CMake cache. The previous test recorded that the mapped worker library matched the built file on disk, but the ledger does not preserve the binary hash/path or the effective compile definitions from that run. We cannot retroactively establish those facts from repository source. At the next approved local diagnostic, inspect the existing build's `CMakeCache.txt` and the mapped worker library identity without rebuilding or loading a model. In particular record `GGML_CUDA_NO_POOL_VMM`, `GGML_CUDA_NO_VMM`, `GGML_CUDA_FORCE_CUBLAS`, `GGML_CUDA_FORCE_MMQ`, CUDA architecture, library path, and SHA-256.

### 4.6 Minimal diagnostic design (proposal only; not implemented or run)

If existing launch logs do not establish `GGML_CUDA_POOL_DEBUG`, add a narrowly scoped, opt-in diagnostic in the llama.cpp fork, gated by a new environment flag such as `GGML_CUDA_PATH_STATS=1`:

1. **Pool selection:** at `ggml_backend_cuda_context::new_pool_for_device()`, log device, stream, selected implementation (`debug`, `temporary-vmm`, or `legacy`), and the relevant effective compile-time/runtime switches. Emit once per pool construction.
2. **Matmul route:** at the central `ggml_cuda_mul_mat()` dispatch, log the first occurrence of each selected route per device and tuple of source/destination types and batch dimensions. Include the early cuBLAS fallback, MMVF/MMF, MMVQ, MMQ-few, MMQ, FP8, and final cuBLAS branches so the diagnostic does not mislabel fallback work. Include `ne11`, relevant tensor dimensions, and compute capability.
3. **Memory sample:** retain the existing synchronized CUDA phase snapshots. Do not add a new per-op `cudaMemGetInfo` synchronization that would perturb every matmul. Correlate existing phase timestamps with external NVML samples during the approved test.
4. **No allocator redesign:** do not change pool sizing, reserve policy, model placement, or admission behavior. The diagnostic should only report selected paths and existing measurements.

This diagnostic can explain why pool stats were absent and which compute route ran. It will not, by itself, reconcile all direct allocation categories or prove reserve compliance; that still requires synchronized CUDA/NVML comparison and separate attribution of direct allocations.
## 5. Source map: already inspected

llama.cpp branch: `bettervramd-vmm`.

| Area | Source file / symbol | What was established |
|---|---|---|
| Context reservations | `src/llama-context.cpp` (or current equivalent): `output_reserve()`, `sched_reserve()` | Context output, scheduler reservation and fit-estimator coverage |
| CUDA pool selection | `ggml/src/ggml-cuda/common.cuh`: `new_pool_for_device()`, `ggml_cuda_pool_leg` | Pool selection and pool-local stats/cache behavior |
| CUDA backend buffers | `ggml/src/ggml-cuda/ggml-cuda.cu`: `ggml_backend_cuda_buffer_type_alloc_buffer()` | Ordinary device allocation path |
| cuBLAS workspace | `ggml/src/ggml-cuda/common.cuh`: `ggml_backend_cuda_context::cublas_handle()` | Direct workspace allocation outside pool stats |
| Matmul dispatch | `ggml/src/ggml-cuda/ggml-cuda.cu`: `ggml_cuda_mul_mat()` | Selects MMVQ/MMQ/MMQ-few or cuBLAS fallback |
| MMVQ selection/scratch | `ggml/src/ggml-cuda/mmvq.cu`: `ggml_cuda_should_use_mmvq()`, `ggml_cuda_op_mul_mat_vec_q()` | Batch/type/architecture selection and pooled Q8_1 scratch |
| MMQ-few selection/scratch | `ggml/src/ggml-cuda/mmq-few.cu`: `ggml_cuda_should_use_mmq_few()` and pool allocations | Alternate quantized path and temporary scratch |
| Build definitions | `ggml/src/ggml-cuda/CMakeLists.txt` | `GGML_CUDA_NO_POOL_VMM`, graph-related compile definitions |
| Model-weight VMM | `ggml/src/ggml-cuda/ggml-cuda-vmm.cu` | Separate VMM mapping implementation |

Repository links:
- [CUDA backend](https://github.com/napolonia/llama.cpp/blob/bettervramd-vmm/ggml/src/ggml-cuda/ggml-cuda.cu)
- [CUDA common/pool implementation](https://github.com/napolonia/llama.cpp/blob/bettervramd-vmm/ggml/src/ggml-cuda/common.cuh)
- [MMVQ implementation](https://github.com/napolonia/llama.cpp/blob/bettervramd-vmm/ggml/src/ggml-cuda/mmvq.cu)
- [MMQ-few implementation](https://github.com/napolonia/llama.cpp/blob/bettervramd-vmm/ggml/src/ggml-cuda/mmq-few.cu)
- [CUDA build configuration](https://github.com/napolonia/llama.cpp/blob/bettervramd-vmm/ggml/src/ggml-cuda/CMakeLists.txt)
- [CUDA VMM implementation](https://github.com/napolonia/llama.cpp/blob/bettervramd-vmm/ggml/src/ggml-cuda/ggml-cuda-vmm.cu)

## 6. Investigation ledger / next actions

### Completed
- [x] Record P4 live reserve breach and CUDA-vs-NVML discrepancy.
- [x] Audit context output, scheduler reservations, fit helper, and principal memory categories.
- [x] Identify the temporary pool's 105% fresh-allocation behavior and bounded retained cache.
- [x] Add pool stats and synchronized CUDA phase instrumentation in the matching fork.
- [x] Attempt `GGML_CUDA_POOL_STATS=1` during real inference; no lines observed.
- [x] Verify worker inherited the setting, loaded library contained instrumentation, and mapped library matched the built file.
- [x] Confirm P5 compile-time temporary-pool selection and model-weight VMM separation.
- [x] Identify direct backend-buffer and cuBLAS workspace allocations outside temporary-pool counters.
- [x] Confirm quantized MMVQ/MMQ code contains explicit temporary-pool allocations.

### Next source-only tasks
- [x] Inspect `ggml_cuda_pool_leg::log_stats()` and its call sites. Stats are emitted on fresh allocation, reuse, and free events; pool destruction is not required.
- [x] Inspect `GGML_CUDA_POOL_DEBUG` handling and worker environment construction. A nonzero value selects the direct-allocation debug pool, which emits no pool stats; the worker inherits the API environment. Whether it was set in the prior API/worker remains unknown.
- [x] Recheck the llama.cpp branch/source SHA. Exact runtime binary metadata cannot be established from GitHub; record it during the next approved local diagnostic without rebuilding.
- [x] Trace source dispatch conditions for SM 6.1. MMQ-few is unavailable; quantized small-batch decode can select MMVQ and its pooled Q8_1 scratch. Exact per-tensor dispatch for the prior run remains unproven without runtime dimensions/type evidence.
- [x] Design a source-only diagnostic proposal: opt-in pool-selector and central matmul-route logging, retaining existing synchronized CUDA phase samples; no implementation or runtime action yet.
- [ ] Reconcile CUDA `cudaMemGetInfo` phase samples with timestamp-correlated NVML samples and betterVRAMd admission estimates.
- [ ] Continue the separate exact-text smoke investigation through the worker IPC/API delivery path. Source inspection so far: `vramd/inference/llama_cpp.py::_generate_chat_completion()` appends each non-empty string `delta.content` verbatim to `state["text"]` and emits the same value; the non-streaming path returns `message.content` without trimming or rewriting. `vramd/api/server.py::_stream_completion()` forwards content deltas as SSE `delta.content` without rewriting, and `_is_incomplete_chat_result()` considers only empty/whitespace text incomplete, so `.` is treated as a completed answer. This points away from API-side punctuation substitution. Check whether the prior raw llama.cpp SSE event already contained `.`, and whether the model/template/prompt produced it. The SSE parser's final unterminated-buffer handling remains a separate framing check. Do not mix this with memory accounting.
- [ ] Only after source audit is complete, present the proposed minimal runtime diagnostic to the user for approval.

### Hardware validation (not authorized yet)
- [ ] User approval and idle-GPU window before any build, model load, inference, or GPU diagnostic.
- [ ] Repeat controlled test with unchanged 512 MiB reserve and unchanged admission policy.
- [ ] Capture synchronized CUDA and NVML samples at comparable phases, including after MTMD encode and during inference.
- [ ] Capture allocator/pool category totals and actual selected matmul path.
- [ ] Demonstrate repeatable reserve compliance before closing P4.

## 7. Session handoff rules

At the start of every P4 session:
1. Read this file first.
2. Check the current llama.cpp branch/commit against the source revision referenced by these notes.
3. Review only the unchecked items in section 6.
4. Update this ledger immediately after each investigation, including negative findings and exact source paths/symbols inspected.
5. Do not redo checked work unless the source revision changed or a specific new observation invalidates a prior conclusion.
6. Keep permanent docs concise: only promote stable findings, decisions, acceptance status, and remaining blockers to the roadmap/status/log.
